"""Mandatory test-entry helper, compiled from its already verified source buffer."""

import hashlib
import importlib
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any, NoReturn, Protocol, TypedDict, cast


class _Context(TypedDict):
    role: int
    outer_deadline_ns: int
    libpython_origin: str
    fds: dict[int, int]
    paths: dict[int, str]
    digests: list[str]


class _NativeBridge(Protocol):
    def context(self) -> _Context: ...
    def now_ns(self) -> int: ...
    def mark_installed(self) -> None: ...
    def authorize_stall_fixture(self) -> None: ...
    def stall_preexec(self) -> NoReturn: ...


_binding = importlib.import_module("_novcheck_cohort_native")
if _binding.__spec__ is None or _binding.__spec__.origin != "built-in":
    raise RuntimeError("actual statically registered native bridge required")
native = cast(_NativeBridge, _binding)


def _digest(path: str | Path) -> str:
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _canonical_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _inventory(root: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for parent, directories, filenames in os.walk(root, followlinks=False):
        for name in sorted(directories + filenames):
            path = Path(parent) / name
            relative = path.relative_to(root).as_posix()
            if relative == "runtime-manifest.json":
                continue
            information = path.lstat()
            entry = {
                "path": relative,
                "mode": stat.S_IMODE(information.st_mode),
                "sha256": None,
                "target": None,
            }
            if stat.S_ISLNK(information.st_mode):
                entry.update(kind="symlink", target=os.readlink(path))
            elif stat.S_ISDIR(information.st_mode):
                entry["kind"] = "directory"
            elif stat.S_ISREG(information.st_mode):
                entry.update(kind="file", sha256=_digest(path))
            else:
                raise RuntimeError("uncovered runtime file kind")
            entries.append(entry)
    return sorted(entries, key=lambda entry: entry["path"])


def install() -> None:
    context = native.context()
    if context["role"] not in (1, 4):
        raise RuntimeError("general test roles are not enabled by startup qualification")
    paths = context["paths"]
    root, runtime, evidence = Path(paths[1]), Path(paths[2]), Path(paths[5])
    manifest_path = runtime / "runtime-manifest.json"
    raw = manifest_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != context["digests"][3]:
        raise RuntimeError("runtime manifest differs from native capability")
    manifest = json.loads(raw)
    if (
        manifest["contract_kind"] != "novcheck-runtime-manifest-v1"
        or manifest["schema_version"] != 1
    ):
        raise RuntimeError("unknown runtime contract")
    if Path(manifest["source_root"]).resolve() != root.resolve():
        raise RuntimeError("foreign source root")
    if Path(manifest["executable"]).resolve() != Path(sys.executable).resolve():
        raise RuntimeError("actual interpreter identity differs")
    if _digest(Path(sys.executable)) != manifest["executable_sha256"]:
        raise RuntimeError("native interpreter bytes differ")
    if sys.version.split()[0] != manifest["python_version"]:
        raise RuntimeError("actual Python version differs")
    if Path(context["libpython_origin"]).resolve() != Path(manifest["libpython"]).resolve():
        raise RuntimeError("actual loaded libpython origin differs")
    if _digest(manifest["libpython"]) != manifest["libpython_sha256"]:
        raise RuntimeError("loaded runtime library differs")
    actual = _inventory(runtime)
    expected = sorted(manifest["files"] + manifest["symlinks"], key=lambda entry: entry["path"])
    if actual != expected or _canonical_digest(actual) != manifest["environment_sha256"]:
        raise RuntimeError("copied runtime inventory differs")
    source_files = manifest["source_files"]
    if (
        not source_files
        or _canonical_digest(source_files) != manifest["source_sha256"]
        or manifest["source_sha256"] != context["digests"][2]
    ):
        raise RuntimeError("missing source authority")
    for entry in source_files:
        relative = Path(entry["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("foreign source inventory path")
        path = root / relative
        if path.is_symlink() or not path.is_file() or _digest(path) != entry["sha256"]:
            raise RuntimeError("source input differs")
        if stat.S_IMODE(path.stat().st_mode) != entry["mode"]:
            raise RuntimeError("source input mode differs")
    if _digest(root / "uv.lock") != manifest["uv_lock_sha256"]:
        raise RuntimeError("locked dependencies differ")
    guard = Path(paths[4])
    if (
        guard.resolve() != Path(manifest["guard"]).resolve()
        or _digest(guard) != manifest["guard_sha256"]
    ):
        raise RuntimeError("native guard artifact differs")
    if _digest(guard.with_suffix(".json")) != manifest["guard_receipt_sha256"]:
        raise RuntimeError("native guard receipt differs")
    sys.path.insert(0, str(root))
    from scripts.recovery.test_cohort.probes import startup_script

    command = json.loads((evidence / "command.json").read_bytes())
    if (
        set(command) != {"control_id", "slots", "argv", "role"}
        or command["role"] != context["role"]
    ):
        raise RuntimeError("unregistered startup control")
    marker = Path(command["slots"]["marker"])
    if (
        not marker.resolve().is_relative_to(evidence.resolve())
        or marker.exists()
        or marker.is_symlink()
    ):
        raise RuntimeError("startup marker must be fresh and confined")
    script = startup_script(command["control_id"], command["slots"])
    flags = list(sys.orig_argv[1:-2])
    if flags not in (["-B"], ["-I", "-B"]):
        raise RuntimeError("unregistered startup flags")
    expected_argv = [sys.executable, *flags, "-c", script]
    if list(sys.orig_argv) != expected_argv or command["argv"] != expected_argv:
        raise RuntimeError("startup producer/argv differs")
    # Only the fixed self-expiring constructor control may reach a real Popen
    # during P1. General role/template authority is a separately tested P2 task.
    import subprocess

    original_popen = subprocess.Popen
    if command["control_id"] in ("constructor-stall", "held-gil"):
        native.authorize_stall_fixture()

    def guarded_popen(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        expected_args = ([sys.executable, "-B", "-c", "raise SystemExit(99)"],)
        if (
            command["control_id"] != "constructor-stall"
            or args != expected_args
            or set(kwargs) != {"preexec_fn", "pass_fds"}
            or kwargs["preexec_fn"] is not native.stall_preexec
            or kwargs["pass_fds"] != (context["fds"][3], context["fds"][6])
        ):
            raise RuntimeError("general child launch is not enabled")
        return original_popen(
            expected_args[0],
            preexec_fn=native.stall_preexec,
            pass_fds=(context["fds"][3], context["fds"][6]),
        )

    setattr(subprocess, "Popen", guarded_popen)
    native.mark_installed()
