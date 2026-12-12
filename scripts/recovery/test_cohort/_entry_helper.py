"""Mandatory test-entry helper, compiled from its already verified source buffer."""

import hashlib
import importlib
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any, NoReturn, Protocol, TypedDict, cast


class NativeContext(TypedDict):
    pid: int
    parent_pid: int
    role: int
    outer_deadline_ns: int
    libpython_origin: str
    fds: dict[int, int]
    paths: dict[int, str]
    digests: list[str]


class NativeBridge(Protocol):
    def context(self) -> NativeContext: ...
    def now_ns(self) -> int: ...
    def mark_installed(self) -> None: ...
    def authorize_stall_fixture(self) -> None: ...
    def stall_preexec(self) -> NoReturn: ...
    def begin_launch(self, deadline: int) -> int: ...
    def finish_launch(self, generation: int) -> None: ...
    def raw_waitpid(self, pid: int, options: int) -> tuple[int, int]: ...
    def record_wait(self, requested: int, options: int, observed: int, status: int) -> None: ...
    def accept_child(
        self, ready: int, ack: int, pid: int, role: int, birth: str, argv: str, deadline: int
    ) -> bool: ...


def native_bridge() -> NativeBridge:
    binding = importlib.import_module("_novcheck_cohort_native")
    if binding.__spec__ is None or binding.__spec__.origin != "built-in":
        raise RuntimeError("actual statically registered native bridge required")
    return cast(NativeBridge, binding)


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


EPOCH_NAME = "_novcheck_runtime_epoch.json"


def runtime_stat_entries(root: Path) -> list[dict[str, Any]]:
    """Actual inode/change-time metadata, without inventing fresh byte hashes."""
    entries: list[dict[str, Any]] = []
    pending = [(os.fspath(root), "")]
    while pending:
        parent, prefix = pending.pop()
        # DirEntry uses the directory traversal's native identity data. Avoid
        # rebuilding thousands of Path objects and issuing redundant lstat calls;
        # every original inode/mode/size/mtime/ctime/link field is still checked.
        with os.scandir(parent) as children:
            for child in children:
                relative = prefix + child.name
                if relative in ("runtime-manifest.json", EPOCH_NAME):
                    continue
                info = child.stat(follow_symlinks=False)
                link = stat.S_ISLNK(info.st_mode)
                if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or link):
                    raise RuntimeError("unsupported runtime epoch file")
                if not link and info.st_mode & 0o222:
                    raise RuntimeError("runtime epoch input remains writable")
                if stat.S_ISDIR(info.st_mode):
                    pending.append((child.path, relative + "/"))
                entries.append(
                    {
                        "path": relative,
                        "device": info.st_dev,
                        "inode": info.st_ino,
                        "mode": info.st_mode,
                        "size": info.st_size,
                        "mtime_ns": info.st_mtime_ns,
                        "ctime_ns": info.st_ctime_ns,
                        "target": os.readlink(child.path) if link else None,
                    }
                )
    return sorted(entries, key=lambda entry: entry["path"])


def verify_locked_metadata(root: Path, manifest: dict[str, Any]) -> bool:
    """Verify an epoch bound as an ordinary file in the full byte manifest.

    The builder/coordinator performs full byte verification. This confirms that
    snapshot's actual immutable file identities and change metadata per entry;
    it never relabels declared file hashes as freshly recomputed ones.
    """
    pins = [entry for entry in manifest["files"] if entry["path"] == EPOCH_NAME]
    if not pins:
        return False  # Explicit legacy profile still performs full byte hashing.
    if len(pins) != 1 or root.is_symlink() or root.stat().st_mode & 0o222:
        raise RuntimeError("runtime epoch root is not immutable")
    epoch_path = root / EPOCH_NAME
    if epoch_path.is_symlink() or not epoch_path.is_file() or epoch_path.stat().st_mode & 0o222:
        raise RuntimeError("runtime epoch record is not immutable")
    if _digest(epoch_path) != pins[0]["sha256"]:
        raise RuntimeError("runtime epoch digest differs")
    epoch = json.loads(epoch_path.read_bytes())
    if set(epoch) != {"contract_kind", "schema_version", "device", "inode", "entries"}:
        raise RuntimeError("unknown runtime epoch fields")
    info = root.stat()
    if (
        epoch["contract_kind"] != "novcheck-runtime-stat-epoch-v1"
        or epoch["schema_version"] != 1
        or epoch["device"] != info.st_dev
        or epoch["inode"] != info.st_ino
        or epoch["entries"] != runtime_stat_entries(root)
    ):
        raise RuntimeError("runtime epoch identity or change metadata differs")
    return True


def install() -> None:
    native = native_bridge()
    context = native.context()
    if context["role"] not in (1, 2, 3, 4, 5, 6):
        raise RuntimeError("unregistered Python role")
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
    platform_source = manifest.get("stdlib_platform")
    if platform_source is not None:
        if Path(platform_source) != Path(sys.base_prefix) / "lib/python3.12/platform.py" or _digest(
            platform_source
        ) != manifest.get("stdlib_platform_sha256"):
            raise RuntimeError("actual stdlib metadata producer differs")
    fast_epoch = verify_locked_metadata(runtime, manifest)
    if not fast_epoch:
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
    from scripts.recovery.test_cohort.births import admit_registered_child, install_birth_observer
    from scripts.recovery.test_cohort.interpreter import record_current_interpreter

    record_current_interpreter(context)

    child_intent = evidence / "births" / context["digests"][1] / "intent.json"
    if child_intent.is_file():
        run = admit_registered_child(context, tuple(sys.orig_argv))
        install_birth_observer(run)
        if context["role"] == 5 and os.path.lexists(
            run.evidence_root / "budget-failure-authority.json"
        ):
            from scripts.recovery.test_cohort.budget_failure import install_budget_boundary

            install_budget_boundary(run)
        elif context["role"] == 5 and (run.evidence_root / "neutral-authority.json").is_file():
            from scripts.recovery.test_cohort.neutral import install_neutral_boundary

            install_neutral_boundary(run)
        if context["role"] == 3:
            import ctypes

            library = ctypes.CDLL(str(guard))
            library.novcheck_guard_install.argtypes = [ctypes.c_int]
            library.novcheck_guard_install.restype = ctypes.c_int
            library.novcheck_guard_is_ready.restype = ctypes.c_int
            if (
                library.novcheck_guard_install(context["fds"][2]) != 0
                or library.novcheck_guard_is_ready() != 1
            ):
                raise RuntimeError("report leaf did not install the actual production guard")
        native.mark_installed()
        return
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
    if command["control_id"].startswith(("birth-parent-", "host-")):
        from scripts.recovery.test_cohort.births import admitted_run

        if command["control_id"] == "birth-parent-constructor-stall":
            native.authorize_stall_fixture()
        install_birth_observer(admitted_run(context))
        native.mark_installed()
        return
    if command["control_id"] in {
        "coordinator-canary",
        "metadata-canary",
        "ordinary-admission-refusal",
        "coordinator-operation",
    }:
        from scripts.recovery.test_cohort.births import admitted_run

        if context["role"] != 1:
            raise RuntimeError("fixed coordinator role substitution")
        install_birth_observer(admitted_run(context))
        native.mark_installed()
        return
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
