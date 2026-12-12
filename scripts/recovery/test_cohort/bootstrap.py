"""Finite fixed-tool bootstrap. Prequalification imports only the stdlib."""

import ast
import ctypes
import fcntl
import hashlib
import json
import math
import os
import select
import shlex
import signal
import stat
import subprocess
import sys
import time
import uuid
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from scripts.recovery.test_cohort.models import (
        CohortRunV1,
        CoordinatorOperationV1,
        RuntimeManifestV1,
        ToolReceiptV1,
        ToolRecipeV1,
    )

FENCE_NAME = "novcheck-macos-execution.blocked"
CLANG = Path("/Library/Developer/CommandLineTools/usr/bin/clang")
LD = Path("/Library/Developer/CommandLineTools/usr/bin/ld")
GIT = Path("/Library/Developer/CommandLineTools/usr/bin/git")
UNAME = Path("/usr/bin/uname")
FILE = Path("/usr/bin/file")
SDK = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk").resolve()
_PROBE_MODES = {"success", "exit7", "deny_fork", "deny_spawn", "resist_term"}
_TRUSTED_TOOL_POPEN = subprocess.Popen


def git_metadata_argv(root: Path) -> tuple[tuple[str, ...], ...]:
    commands: list[tuple[str, ...]] = []
    for name, producer in (
        ("scripts/recovery/local_batches.py", "source_tree_identity"),
        ("scripts/recovery/macos_batches.py", "source_identity"),
    ):
        tree = ast.parse((root / name).read_text())
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == producer
        )
        for call in ast.walk(function):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "check_output"
                and call.args
                and isinstance(call.args[0], ast.List)
            ):
                continue
            values: list[str] = []
            for item in call.args[0].elts:
                if isinstance(item, ast.Constant) and isinstance(item.value, str):
                    values.append(item.value)
                elif (
                    isinstance(item, ast.Call)
                    and isinstance(item.func, ast.Name)
                    and item.func.id == "str"
                    and len(item.args) == 1
                    and isinstance(item.args[0], ast.Name)
                    and item.args[0].id == "cwd"
                ):
                    values.append(str(root.resolve()))
                else:
                    raise ValueError("metadata producer now has an unreviewed argv expression")
            if tuple(values[:4]) != ("git", "--no-optional-locks", "-C", str(root.resolve())):
                raise ValueError("unreviewed metadata prefix")
            if tuple(values[4:]) not in {
                ("ls-files", "--cached", "--others", "--exclude-standard", "-z"),
                ("rev-parse", "HEAD"),
            }:
                raise ValueError("unreviewed metadata operation")
            commands.append(tuple(values))
    result = tuple(dict.fromkeys(commands))
    if len(result) != 2:
        raise ValueError("both exact original metadata operations are required")
    return result


def platform_source_path() -> Path:
    return Path(sys.base_prefix) / "lib/python3.12/platform.py"


def system_metadata_argv(executable: Path) -> tuple[tuple[str, ...], ...]:
    tree = ast.parse(platform_source_path().read_text())
    processor = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "_Processor"
    )
    producers = [
        next(
            node
            for node in processor.body
            if isinstance(node, ast.FunctionDef) and node.name == "from_subprocess"
        ),
        next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "_syscmd_file"
        ),
    ]
    commands: list[tuple[str, ...]] = []
    for producer in producers:
        calls = [
            node
            for node in ast.walk(producer)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "check_output"
        ]
        if len(calls) != 1 or not isinstance(calls[0].args[0], ast.List):
            raise ValueError("unreviewed stdlib metadata source shape")
        values: list[str] = []
        for value in calls[0].args[0].elts:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                values.append(value.value)
            elif isinstance(value, ast.Name) and value.id == "target":
                values.append(str(executable.resolve()))
            else:
                raise ValueError("unreviewed stdlib metadata argv expression")
        commands.append(tuple(values))
    if commands != [("uname", "-p"), ("file", "-b", str(executable.resolve()))]:
        raise ValueError("unreviewed stdlib metadata command")
    return tuple(commands)


def _tool_executable(recipe: Mapping[str, Any]) -> Path:
    if recipe["profile"] == "git_metadata":
        return GIT
    if recipe["profile"] == "system_metadata":
        return {"uname": UNAME, "file": FILE}[recipe["argv"][0]]
    return Path(recipe["argv"][0])


@contextmanager
def _tool_admission(root: Path, recipe: Mapping[str, Any]) -> Generator[bool]:
    if recipe["profile"] not in ("git_metadata", "system_metadata"):
        with admission(root):
            yield False
        return
    from scripts.recovery.test_cohort._entry_helper import native_bridge

    context = native_bridge().context()
    if (
        context["role"] != 1
        or Path(context["paths"][1]) != root
        or context["digests"][0] != recipe["admission_identity"]
    ):
        raise ValueError("metadata requires the exact actual coordinator admission")
    actual = os.fstat(context["fds"][1])
    expected = (root / ".git/novcheck-resource.lock").stat()
    if (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
        raise ValueError("metadata coordinator does not own the actual common lock")
    fcntl.flock(context["fds"][1], fcntl.LOCK_EX | fcntl.LOCK_NB)
    if recipe["profile"] == "system_metadata":
        manifest = json.loads((Path(context["paths"][2]) / "runtime-manifest.json").read_bytes())
        if manifest.get("stdlib_platform") != str(platform_source_path()) or manifest.get(
            "stdlib_platform_sha256"
        ) != digest_file(platform_source_path()):
            raise ValueError("system metadata requires its pinned actual stdlib producer")
        if (
            recipe["argv"][0] == "file"
            and Path(recipe["argv"][2]) != (Path(context["paths"][2]) / "bin/python").resolve()
        ):
            raise ValueError("file metadata may inspect only the actual coordinator interpreter")
    marker = json.loads((root / ".git" / FENCE_NAME).read_bytes())
    if (
        marker.get("kind") != "novcheck-owned-admission-refusal-control-v1"
        or marker.get("run") != context["digests"][0]
    ):
        from scripts.recovery.test_cohort.owned_control import assert_continuation_binding

        assert_continuation_binding(root, context)
    yield True


@contextmanager
def admission(root: Path) -> Generator[int]:
    git = root.resolve() / ".git"
    descriptor = os.open(
        git / "novcheck-resource.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("common demanding-work admission lock is held") from exc
        if (git / FENCE_NAME).exists() or (git / FENCE_NAME).is_symlink():
            raise ValueError("retained global fence prevents admission")
        yield descriptor
    finally:
        os.close(descriptor)


def startup_deadline_ns(*, now_ns: int, owner_deadline_ns: int, cleanup_ns: int) -> int:
    deadline = min(now_ns + 5_000_000_000, owner_deadline_ns - cleanup_ns)
    if cleanup_ns <= 0 or deadline <= now_ns:
        raise ValueError("no startup budget remains after reserved cleanup")
    return deadline


class _Timespec(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]


def current_host_identity() -> dict[str, str]:
    """Observe actual Mac hardware/boot identities without spawning a helper."""
    if sys.platform != "darwin":
        raise ValueError("Darwin host/boot identity required")
    system = ctypes.CDLL(None, use_errno=True)
    get_uuid = system.gethostuuid
    get_uuid.argtypes = [ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(_Timespec)]
    get_uuid.restype = ctypes.c_int
    machine = (ctypes.c_ubyte * 16)()
    wait = _Timespec(0, 100_000_000)
    if get_uuid(machine, ctypes.byref(wait)) or not any(machine):
        raise ValueError("actual machine identity unavailable")
    sysctl = system.sysctlbyname
    sysctl.argtypes = [
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    sysctl.restype = ctypes.c_int
    boot = ctypes.create_string_buffer(128)
    size = ctypes.c_size_t(len(boot))
    if sysctl(b"kern.bootsessionuuid", boot, ctypes.byref(size), None, 0):
        raise ValueError("actual boot-session identity unavailable")
    if not 1 <= size.value <= len(boot):
        raise ValueError("invalid boot-session identity")
    boot_bytes = uuid.UUID(boot.raw[: size.value].rstrip(b"\0").decode("ascii")).bytes
    return {
        "machine_digest": hashlib.sha256(bytes(machine)).hexdigest(),
        "boot_digest": hashlib.sha256(boot_bytes).hexdigest(),
    }


def birth_incident(
    *, run_id: str, evidence: Path, started_ns: int, identity: Mapping[str, str]
) -> dict[str, Any]:
    for name in ("machine_digest", "boot_digest"):
        value = identity.get(name)
        if (
            not isinstance(value, str)
            or len(value) != 64
            or any(c not in "0123456789abcdef" for c in value)
        ):
            raise ValueError("observed machine and boot identity required before birth")
    return {
        "run": run_id,
        "evidence": str(evidence),
        "started_ns": started_ns,
        "kind": "novcheck-tool-birth-intent-v1",
        **identity,
    }


def validate_tool_recipe(
    recipe: Mapping[str, Any], *, root: Path, evidence: Path
) -> dict[str, Any]:
    keys = {
        "contract_kind",
        "schema_version",
        "profile",
        "argv",
        "source_digests",
        "output_paths",
        "timeout_seconds",
        "cleanup_seconds",
        "admission_identity",
        "plan_receipt",
    }
    if set(recipe) != keys or recipe["contract_kind"] != "novcheck-tool-recipe-v1":
        raise ValueError("unknown tool recipe fields or contract")
    if type(recipe["schema_version"]) is not int or recipe["schema_version"] != 1:
        raise ValueError("unknown tool recipe version")
    for name, maximum in (("timeout_seconds", 30), ("cleanup_seconds", 5)):
        value = recipe[name]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= maximum:
            raise ValueError("invalid finite tool budget")
    raw_argv = recipe["argv"]
    if not isinstance(raw_argv, (tuple, list)):
        raise ValueError("explicit native argv required")
    argv_items = cast("list[object] | tuple[object, ...]", raw_argv)
    argv = tuple(_text(value) for value in argv_items)
    if not argv or any("\0" in value for value in argv):
        raise ValueError("explicit native argv required")
    if any(
        value.startswith(("@", "-fplugin", "-fpass-plugin")) or value in ("-load", "-plugin")
        for value in argv
    ):
        raise ValueError("compiler plugins/response files are not authorized")
    allowed = {"clang_plan": CLANG, "clang_cc1": CLANG, "ld": LD}
    profile = recipe["profile"]
    if profile in allowed:
        if Path(argv[0]) != allowed[profile]:
            raise ValueError("unlisted native tool")
        if profile == "clang_plan" and "-###" not in argv:
            raise ValueError("compiler planning must not execute compiler jobs")
    elif profile not in ("native_tool_probe", "git_metadata", "system_metadata"):
        raise ValueError("unlisted tool profile")
    else:
        if profile == "git_metadata" and argv not in git_metadata_argv(root):
            raise ValueError("unlisted original metadata argv")
        if profile == "system_metadata":
            target = (
                Path(argv[2]) if len(argv) == 3 and argv[0] == "file" else root / ".venv/bin/python"
            )
            if argv not in system_metadata_argv(target):
                raise ValueError("unlisted original stdlib metadata argv")
    if not evidence.resolve().is_relative_to(root.resolve()):
        raise ValueError("tool evidence must be confined to the source root")
    raw_sources = recipe["source_digests"]
    if not isinstance(raw_sources, dict) or not raw_sources:
        raise ValueError("pinned source inputs required")
    sources = {_text(k): _text(v) for k, v in cast("dict[object, object]", raw_sources).items()}
    if profile in ("git_metadata", "system_metadata") and not all(
        str(root / name) in sources
        for name in ("scripts/recovery/local_batches.py", "scripts/recovery/macos_batches.py")
    ):
        raise ValueError("both original metadata source producers must be pinned")
    for name, digest in sources.items():
        path = Path(name)
        if (
            not path.is_absolute()
            or not path.resolve().is_relative_to(root.resolve())
            or path.is_symlink()
            or not path.is_file()
            or digest_file(path) != digest
        ):
            raise ValueError("source input changed or escaped source root")
    raw_outputs = recipe["output_paths"]
    if not isinstance(raw_outputs, (tuple, list)):
        raise ValueError("explicit output path list required")
    outputs = tuple(
        _text(value) for value in cast("list[object] | tuple[object, ...]", raw_outputs)
    )
    parent_scope = evidence.resolve()
    if recipe["profile"] != "clang_plan" and isinstance(recipe["plan_receipt"], str):
        parent_scope = Path(recipe["plan_receipt"]).resolve().parent
    for name in outputs:
        path = Path(name)
        if not path.is_absolute() or not path.resolve().is_relative_to(parent_scope):
            raise ValueError("output path escapes fresh evidence")
        if path.exists() or path.is_symlink():
            raise ValueError("output path is not fresh")
    if "-o" in argv:
        position = argv.index("-o")
        if position + 1 >= len(argv) or argv[position + 1] not in outputs:
            raise ValueError("unlisted compiler output")
    if profile == "clang_plan":
        if recipe["plan_receipt"] is not None:
            raise ValueError("compiler planner cannot consume a fabricated plan")
        inputs = [arg for arg in argv[1:] if arg in sources]
        if not inputs or any(
            Path(name).suffix == ".c"
            and Path(name).name not in {"tool_probe.c", "entry.c", "guardian.c", "protocol.c"}
            for name in inputs
        ):
            raise ValueError("unlisted compiler input")
    elif profile in ("git_metadata", "system_metadata"):
        if recipe["plan_receipt"] is not None or outputs:
            raise ValueError("metadata cannot consume a tool plan or create outputs")
    else:
        parent_path = recipe["plan_receipt"]
        if not isinstance(parent_path, str):
            raise ValueError("actual source-bound parent tool receipt required")
        parent = Path(parent_path)
        if parent.is_symlink() or not parent.resolve().is_relative_to(root.resolve()):
            raise ValueError("foreign parent tool receipt")
        previous = json.loads(parent.read_text())
        if previous.get("state") != "SUCCEEDED" or previous.get("exit_code") != 0:
            raise ValueError("incomplete parent tool receipt")
        if profile in ("clang_cc1", "ld"):
            if (
                previous.get("profile") != "clang_plan"
                or list(argv) not in previous["planned_jobs"]
            ):
                raise ValueError("command was not produced by actual compiler planning")
            if profile == "clang_cc1" and "-cc1" not in argv:
                raise ValueError("direct compiler frontend required")
        elif profile == "native_tool_probe":
            if previous.get("profile") != "ld" or len(argv) != 2 or argv[1] not in _PROBE_MODES:
                raise ValueError("unlisted fixed native probe")
            if previous["artifacts"].get(argv[0]) != digest_file(Path(argv[0])):
                raise ValueError("native probe binary does not match actual link receipt")
    return dict(recipe)


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("string required in fixed tool recipe")
    return value


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def write_record_new(path: Path, value: object) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(_json_bytes(value) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def hard_deadline(seconds: float) -> Generator[None]:
    """Kernel default signal, armed before construction; never extend an outer timer."""
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("finite hard deadline required")
    started = time.monotonic()
    previous = signal.getitimer(signal.ITIMER_REAL)
    handler = signal.getsignal(signal.SIGALRM)
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, min(seconds, previous[0]) if previous[0] else seconds)
    try:
        yield
    finally:
        elapsed = time.monotonic() - started
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, handler)
        if previous[0]:
            signal.setitimer(signal.ITIMER_REAL, max(0.000001, previous[0] - elapsed), previous[1])


def _install_no_fork() -> None:
    if sys.platform != "darwin":
        raise ValueError("fixed bootstrap policy requires Darwin")
    sandbox = ctypes.CDLL("/usr/lib/libsandbox.dylib", use_errno=True)
    install = sandbox.sandbox_init
    install.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_void_p)]
    install.restype = ctypes.c_int
    error = ctypes.c_void_p()
    if install(b"(version 1)(allow default)(deny process-fork)", 0, ctypes.byref(error)):
        raise ValueError("native no-fork policy installation failed")


def _tool_environment(directory: Path) -> dict[str, str]:
    return {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TMPDIR": str(directory)}


def _metadata_environment(recipe: Mapping[str, Any]) -> dict[str, str]:
    actual = dict(os.environ)
    if recipe["profile"] == "system_metadata" and recipe["argv"][0] == "file":
        actual["LC_ALL"] = "C"
    return actual


def _leaf(recipe_path: Path, expected: str, ready: int, ack: int) -> int:
    if min(ready, ack) < 3 or ready == ack:
        return 70
    if any(not stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (ready, ack)):
        return 70
    data = recipe_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        return 70
    capability = json.loads(data)
    root, directory = Path(capability["root"]), Path(capability["evidence"])
    recipe = validate_tool_recipe(capability["recipe"], root=root, evidence=directory)
    for name, digest in capability["bootstrap_pins"].items():
        if digest_file(Path(name)) != digest:
            return 70
    remaining = capability["hard_deadline_ns"] / 1e9 - time.monotonic()
    if remaining <= 0:
        return 70
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, remaining)
    _install_no_fork()
    message = _json_bytes({"pid": os.getpid(), "recipe_sha256": expected, "policy": "no-fork"})
    os.write(ready, message + b"\n")
    os.close(ready)
    if not select.select([ack], [], [], remaining)[0] or os.read(ack, 1) != b"A":
        return 70
    os.close(ack)
    if recipe["profile"] in ("git_metadata", "system_metadata"):
        environment = _metadata_environment(recipe)
        if (
            hashlib.sha256(_json_bytes(environment)).hexdigest()
            != capability["exec_environment_sha256"]
        ):
            return 70
    else:
        environment = _tool_environment(directory)
    os.execve(_tool_executable(recipe), recipe["argv"], environment)
    return 70


def _planned_jobs(log: Path) -> list[list[str]]:
    jobs: list[list[str]] = []
    for line in log.read_text(errors="strict").splitlines():
        if line.lstrip().startswith('"/'):
            argv = shlex.split(line)
            if not argv or Path(argv[0]) not in (CLANG, LD):
                raise ValueError("compiler planner produced an unlisted tool")
            jobs.append(argv)
    if not jobs:
        raise ValueError("compiler planner produced no direct jobs")
    return jobs


def run_tool_recipe(recipe: "ToolRecipeV1", *, root: Path, evidence: Path) -> "ToolReceiptV1":
    from scripts.recovery.test_cohort.models import ToolReceiptV1

    return ToolReceiptV1.model_validate(
        _execute_tool(recipe.model_dump(mode="json"), root=root, evidence=evidence)
    )


def _execute_tool(
    values: dict[str, Any], *, root: Path, evidence: Path, withhold_ack: bool = False
) -> dict[str, Any]:
    root, evidence = root.resolve(), evidence.resolve()
    recipe = validate_tool_recipe(values, root=root, evidence=evidence)
    with _tool_admission(root, recipe) as inherited_admission:
        evidence.mkdir(parents=True, exist_ok=False, mode=0o700)
        timeout, grace = recipe["timeout_seconds"], recipe["cleanup_seconds"]
        started = time.monotonic_ns()
        hard_ns = started + int((timeout + grace) * 1e9)
        nonce = os.urandom(32).hex()
        fence = (
            evidence / "tool.execution.blocked"
            if inherited_admission
            else root / ".git" / FENCE_NAME
        )
        incident = birth_incident(
            run_id=nonce, evidence=evidence, started_ns=started, identity=current_host_identity()
        )
        write_record_new(fence, incident)
        fence_stat = fence.stat()
        exec_environment = (
            _metadata_environment(recipe)
            if recipe["profile"] in ("git_metadata", "system_metadata")
            else _tool_environment(evidence)
        )
        capability = {
            "root": str(root),
            "evidence": str(evidence),
            "recipe": recipe,
            "hard_deadline_ns": hard_ns,
            "exec_environment_sha256": hashlib.sha256(_json_bytes(exec_environment)).hexdigest(),
            "bootstrap_pins": {
                str(Path(__file__).resolve()): digest_file(Path(__file__).resolve()),
                str((root / ".venv/bin/python").resolve()): digest_file(root / ".venv/bin/python"),
                str(_tool_executable(recipe).resolve()): digest_file(_tool_executable(recipe)),
                str(SDK / "SDKSettings.json"): digest_file(SDK / "SDKSettings.json"),
                **(
                    {str(platform_source_path()): digest_file(platform_source_path())}
                    if recipe["profile"] == "system_metadata"
                    else {}
                ),
            },
        }
        cap_path = evidence / "tool-capability.json"
        write_record_new(cap_path, capability)
        write_record_new(evidence / "intent.json", incident)
        cap_digest = digest_file(cap_path)
        ready_r, ready_w = os.pipe()
        ack_r, ack_w = os.pipe()
        ready_seen = ack_sent = timed_out = False
        process: subprocess.Popen[bytes] | None = None
        raw_wait: tuple[int, int] | None = None
        error: str | None = None
        log = evidence / "tool.log"
        stderr_path = evidence / "tool.stderr"
        stderr_fd = (
            os.open(stderr_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            if recipe["profile"] in ("git_metadata", "system_metadata")
            else -1
        )
        with hard_deadline(timeout + grace):
            try:
                with log.open("xb") as output:
                    process = _TRUSTED_TOOL_POPEN(
                        [
                            str(root / ".venv/bin/python"),
                            "-I",
                            "-B",
                            str(Path(__file__).resolve()),
                            "tool-leaf",
                            str(cap_path),
                            cap_digest,
                            str(ready_w),
                            str(ack_r),
                        ],
                        cwd=root,
                        env=exec_environment,
                        stdin=subprocess.DEVNULL,
                        stdout=output,
                        stderr=stderr_fd if stderr_fd >= 0 else subprocess.STDOUT,
                        pass_fds=(ready_w, ack_r),
                        start_new_session=True,
                    )
                    os.close(ready_w)
                    ready_w = -1
                    os.close(ack_r)
                    ack_r = -1
                    deadline = startup_deadline_ns(
                        now_ns=started, owner_deadline_ns=hard_ns, cleanup_ns=int(grace * 1e9)
                    )
                    message = bytearray()
                    while time.monotonic_ns() < deadline and b"\n" not in message:
                        remaining = (deadline - time.monotonic_ns()) / 1e9
                        if select.select([ready_r], [], [], max(0, remaining))[0]:
                            part = os.read(ready_r, 4096)
                            if not part:
                                break
                            message.extend(part)
                            if len(message) > 4096:
                                raise ValueError("oversized tool READY")
                    ready_seen = json.loads(message) == {
                        "pid": process.pid,
                        "recipe_sha256": cap_digest,
                        "policy": "no-fork",
                    }
                    if not ready_seen:
                        raise ValueError("tool startup did not produce its actual READY")
                    if not withhold_ack:
                        os.write(ack_w, b"A")
                        ack_sent = True
                    soft_end = started / 1e9 + timeout
                    while time.monotonic() < soft_end:
                        actual = os.waitpid(process.pid, os.WNOHANG)
                        if actual[0]:
                            raw_wait = actual
                            break
                        time.sleep(0.005)
                    if raw_wait is None:
                        timed_out = True
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            finally:
                if stderr_fd >= 0:
                    os.close(stderr_fd)
                if process is not None and raw_wait is None:
                    actual = os.waitpid(process.pid, os.WNOHANG)
                    if actual[0]:
                        raw_wait = actual
                    else:
                        os.kill(process.pid, signal.SIGTERM)
                        term_end = min(time.monotonic() + grace / 2, hard_ns / 1e9 - 0.05)
                        while time.monotonic() < term_end:
                            actual = os.waitpid(process.pid, os.WNOHANG)
                            if actual[0]:
                                raw_wait = actual
                                break
                            time.sleep(0.005)
                        if raw_wait is None:
                            os.kill(process.pid, signal.SIGKILL)
                            raw_wait = os.waitpid(process.pid, 0)
                for descriptor in (ready_r, ready_w, ack_r, ack_w):
                    if descriptor >= 0:
                        os.close(descriptor)
                if process is not None and raw_wait is not None:
                    process.returncode = os.waitstatus_to_exitcode(raw_wait[1])
        exit_code = os.waitstatus_to_exitcode(raw_wait[1]) if raw_wait else None
        write_record_new(
            evidence / "actual-wait.json",
            {
                "actual_pid": process.pid if process else None,
                "raw_wait": raw_wait,
                "exit_code": exit_code,
                "ready": ready_seen,
                "ack": ack_sent,
            },
        )
        unchanged = all(
            digest_file(Path(name)) == digest for name, digest in recipe["source_digests"].items()
        )
        cleanup = raw_wait is not None and ready_seen and unchanged
        state = (
            "SUCCEEDED"
            if cleanup and ack_sent and not timed_out and exit_code == 0 and not error
            else "FAILED"
        )
        artifacts: dict[str, str] = {}
        if state == "SUCCEEDED" and recipe["profile"] != "clang_plan":
            for name in recipe["output_paths"]:
                path = Path(name)
                if path.is_symlink() or not path.is_file():
                    state, error = "FAILED", "expected tool output missing"
                    break
                artifacts[name] = digest_file(path)
        planned_jobs: list[list[str]] = []
        if state == "SUCCEEDED" and recipe["profile"] == "clang_plan":
            try:
                planned_jobs = _planned_jobs(log)
            except ValueError as exc:
                state, error = "FAILED", str(exc)
        result: dict[str, Any] = {
            "contract_kind": "novcheck-tool-receipt-v1",
            "schema_version": 1,
            "profile": recipe["profile"],
            "argv": recipe["argv"],
            "recipe_sha256": cap_digest,
            "source_digests": recipe["source_digests"],
            "state": state,
            "actual_pid": process.pid if process else None,
            "raw_wait": raw_wait,
            "exit_code": exit_code,
            "ready": ready_seen,
            "ack": ack_sent,
            "timed_out": timed_out,
            "cleanup_complete": cleanup,
            "error": error,
            "started_ns": started,
            "finished_ns": time.monotonic_ns(),
            "log_sha256": digest_file(log),
            "stderr_sha256": digest_file(stderr_path) if stderr_path.exists() else None,
            "artifacts": artifacts,
            "planned_jobs": planned_jobs,
        }
        if cleanup:
            current = fence.stat()
            if (current.st_dev, current.st_ino) != (
                fence_stat.st_dev,
                fence_stat.st_ino,
            ) or json.loads(fence.read_text()) != incident:
                result["state"] = "INCOMPLETE"
                result["cleanup_complete"] = False
            else:
                fence.unlink()
        else:
            result["state"] = "INCOMPLETE"
        write_record_new(evidence / "receipt.json", result)
        return result


def run_missing_ack_control(
    recipe: "ToolRecipeV1", *, root: Path, evidence: Path
) -> dict[str, Any]:
    if recipe.profile != "native_tool_probe" or recipe.argv[-1] != "success":
        raise ValueError("missing-ACK control requires the fixed successful native probe")
    return _execute_tool(
        recipe.model_dump(mode="json"), root=root, evidence=evidence, withhold_ack=True
    )


def qualify_tools(*, root: Path, evidence: Path) -> dict[str, Any]:
    # Import the test-only orchestration only after the direct stdlib front door.
    sys.path.insert(0, str(root.resolve()))
    from scripts.recovery.test_cohort.probes import qualify_native_tools

    return qualify_native_tools(root=root, evidence=evidence)


def qualify_entry(*, root: Path, evidence: Path) -> dict[str, Any]:
    sys.path.insert(0, str(root.resolve()))
    from scripts.recovery.test_cohort.entry_probes import qualify_native_entry

    return qualify_native_entry(root=root, evidence=evidence)


def qualify_births(
    *, root: Path, evidence: Path, reuse_build: Path | None = None
) -> dict[str, Any]:
    sys.path.insert(0, str(root.resolve()))
    from scripts.recovery.test_cohort.birth_probes import qualify_native_births

    return qualify_native_births(root=root, evidence=evidence, reuse_build=reuse_build)


def qualify_controller(
    *,
    root: Path,
    evidence: Path,
    reuse_build: Path | None = None,
    runtime: "RuntimeManifestV1 | None" = None,
) -> dict[str, Any]:
    sys.path.insert(0, str(root.resolve()))
    from scripts.recovery.test_cohort.controller_probes import qualify_native_controller

    return qualify_native_controller(
        root=root, evidence=evidence, reuse_build=reuse_build, runtime=runtime
    )


def validate_runtime_input(run: "CohortRunV1", runtime: "RuntimeManifestV1") -> "RuntimeManifestV1":
    from scripts.recovery.test_cohort.models import RuntimeManifestV1

    raw = run.runtime_manifest.read_bytes()
    actual = RuntimeManifestV1.model_validate_json(raw)
    if (
        hashlib.sha256(raw).hexdigest() != run.runtime_sha256
        or actual != runtime
        or actual.source_root != run.source_root
        or actual.source_sha256 != run.source_sha256
        or actual.environment_sha256 != run.environment_sha256
    ):
        raise ValueError("supplied runtime differs from the capability-pinned runtime")
    return actual


def run_coordinator(
    *,
    root: Path,
    runtime: "RuntimeManifestV1",
    run: "CohortRunV1",
    operation: "CoordinatorOperationV1",
) -> dict[str, Any]:
    """Closed qualified front door; supplied absolute allowances are never reset."""
    from scripts.recovery.test_cohort.cli import validate_operation
    from scripts.recovery.test_cohort.entry_probes import fixed_entry_case, source_inventory
    from scripts.recovery.test_cohort.original_templates import owner_allowance
    from scripts.recovery.test_cohort.qualification import require_qualified_entry

    root = root.resolve()
    # Every demanding route remains fenced, including a malformed or stale request.
    with admission(root):
        validate_runtime_input(run, runtime)
        command = validate_operation(run, operation)
        host = current_host_identity()
        _, reserve = owner_allowance(command.owner)
        if (
            run.source_root != root
            or run.machine_digest != host["machine_digest"]
            or run.boot_digest != host["boot_digest"]
            or not run.evidence_root.is_relative_to(root / ".novelty-harness/alpha-evidence")
            or runtime.source_files != source_inventory(root)
            or run.cleanup_deadline_ns - run.owner_deadline_ns < (reserve - 1) * 1_000_000_000
        ):
            raise ValueError("coordinator source/host/scope differs")
        require_qualified_entry(
            run, run.runtime_manifest.parent.parent / "entry-qualification.json"
        )
    return fixed_entry_case(
        root,
        runtime,
        run.evidence_root,
        "coordinator-operation",
        isolated=True,
        admitted_run_spec=run,
        operation=command,
    )


def coordinator_cli(arguments: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="test-cohort coordinator")
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    subparsers = parser.add_subparsers(dest="operation", required=True)
    collect = subparsers.add_parser("collect")
    collect.add_argument("--output", type=Path, required=True)
    collect.add_argument("--owners", nargs="+", required=True)
    execute = subparsers.add_parser("run")
    execute.add_argument("--output", type=Path, required=True)
    execute.add_argument("--inventory", type=Path, required=True)
    execute.add_argument("--owner", required=True)
    verify = subparsers.add_parser("verify")
    verify.add_argument("--receipt", type=Path, required=True)
    verify.add_argument("--output", type=Path)
    options = parser.parse_args([value for value in arguments if value != "--"])
    root = Path(__file__).resolve().parents[3]
    for value in (options.runtime, options.run):
        if not value.absolute().resolve().is_relative_to(root / ".novelty-harness/alpha-evidence"):
            raise ValueError("coordinator inputs must be owned local evidence")
    raw = json.loads(options.runtime.read_bytes())
    if raw.get("source_root") != str(root):
        raise ValueError("coordinator runtime has a foreign source root")
    sys.path.insert(0, str(root))
    from scripts.recovery.test_cohort.models import (
        CohortRunV1,
        CoordinatorOperationV1,
        RuntimeManifestV1,
    )

    runtime = RuntimeManifestV1.model_validate(raw)
    run = CohortRunV1.model_validate_json(options.run.read_bytes())
    if options.operation == "collect":
        if len(options.owners) != 1:
            raise ValueError(
                "one complete owner per finite coordinator; collect remaining owners sequentially"
            )
        owner, inventory, receipt = options.owners[0], None, None
    elif options.operation == "run":
        owner, inventory, receipt = options.owner, options.inventory, None
    else:
        if len(run.owners) != 1:
            raise ValueError("verify requires one exact owner scope")
        owner, inventory, receipt = run.owners[0], None, options.receipt
    operation = CoordinatorOperationV1(
        contract_kind="novcheck-coordinator-operation-v1",
        schema_version=1,
        operation=options.operation,
        owner=owner,
        output=options.output or run.evidence_root / "verification",
        inventory=inventory,
        receipt=receipt,
    )
    result = run_coordinator(root=root, runtime=runtime, run=run, operation=operation)
    print(json.dumps(result, sort_keys=True))
    return result["exit_code"] if result["exit_code"] is not None else 1


def recovery_cli(arguments: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="test-cohort recover")
    parser.add_argument("--incident", type=Path, required=True)
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args(arguments)
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root))
    from scripts.recovery.test_cohort.controller import recover_incident

    # This command performs no restart, launch or execution. It is unavailable
    # without separate attended-restart authority and the observed changed boot.
    result = recover_incident(
        options.incident, options.authorization, root=root, evidence=options.output
    )
    print(result.model_dump_json())
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "recover":
        raise SystemExit(recovery_cli(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "coordinator":
        raise SystemExit(coordinator_cli(sys.argv[2:]))
    if len(sys.argv) == 6 and sys.argv[1] == "tool-leaf":
        raise SystemExit(_leaf(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]), int(sys.argv[5])))
    raise SystemExit("only a fixed authorized bootstrap operation is accepted")
