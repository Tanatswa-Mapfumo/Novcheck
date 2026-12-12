"""Direct unreaped-child ownership with native Darwin no-descendant enforcement."""

import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from novelty_harness.web.jobs import REPORT_FORMATS, REQUIRED_FORMATS, atomic_json
from novelty_harness.web.macos_child import BootstrapModule, MacBootstrapRecipe
from novelty_harness.web.macos_guard import verify_native_guard
from novelty_harness.web.supervision import OwnedResult, validate_deadline


def _read_worker_result(directory: Path) -> dict[str, JsonValue] | None:
    from novelty_harness.web.worker import WorkerReport

    try:
        path = directory / "worker-result.json"
        if path.is_symlink() or path.stat().st_size > 1024 * 1024:
            return None
        report = WorkerReport.model_validate_json(path.read_bytes(), strict=True)
        if not REQUIRED_FORMATS <= set(report.outputs) <= REPORT_FORMATS:
            return None
        return report.model_dump(mode="json")
    except (OSError, ValueError):
        return None


def run_guarded_module(
    module: str,
    arguments: tuple[str, ...],
    *,
    cwd: Path,
    directory: Path,
    lock_fd: int,
    native_library: Path,
    timeout_seconds: float,
    fence_path: Path | None = None,
) -> OwnedResult:
    validate_deadline(timeout_seconds)
    if sys.platform != "darwin" or threading.active_count() != 1:
        raise RuntimeError("use a fresh dedicated Darwin supervisor")
    if module not in {"scripts.recovery.pytest_child", "novelty_harness.web.worker"} or (
        module == "novelty_harness.web.worker"
        and (
            len(arguments) != 3
            or Path(arguments[0]).absolute() != directory.absolute()
            or Path(arguments[2]).absolute() != native_library.absolute()
        )
    ):
        raise ValueError("operation module is not allowed")
    binary_hash = verify_native_guard(native_library)
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    identity = os.fstat(lock_fd)
    receipt = directory / "supervision.json"
    fence = fence_path if fence_path is not None else directory.parent / "execution.blocked"
    if directory.is_symlink() or receipt.exists() or fence.is_symlink():
        raise ValueError("operation cannot overwrite existing state")
    descriptor = os.open(fence, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump({"job_id": directory.name}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    started = time.monotonic()
    lease_read, lease_write = os.pipe()
    ready_read, ready_write = os.pipe()
    ack_read, ack_write = os.pipe()
    descriptors = {lease_read, lease_write, ready_read, ready_write, ack_read, ack_write}
    previous = {
        s: signal.getsignal(s)
        for s in (signal.SIGCHLD, signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    stopped = False

    def stop(signum: int, frame: object) -> None:
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    process: subprocess.Popen[bytes] | None = None
    exit_code: int | None = None
    ownership_lost = False
    ready = False
    dispatched = False
    timed_out = False
    cleanup_started: float | None = None
    termination_sent = False
    kill_sent = False
    error: str | None = None
    buffer = b""
    try:
        recipe = MacBootstrapRecipe(
            module=cast(BootstrapModule, module),
            arguments=arguments,
            native_library=native_library,
            binary_sha256=binary_hash,
            lease_fd=lease_read,
            ready_fd=ready_write,
            ack_fd=ack_read,
            lock_fd=lock_fd,
        )
        recipe_path = directory / "bootstrap.json"
        atomic_json(recipe_path, recipe.model_dump(mode="json"))
        environment = os.environ.copy()
        for key in (
            "PYTHONPATH",
            "PYTHONHOME",
            "PYTHONSTARTUP",
            "PYTHONINSPECT",
            "DYLD_INSERT_LIBRARIES",
            "DYLD_LIBRARY_PATH",
            "LD_PRELOAD",
        ):
            environment.pop(key, None)
        with (directory / "worker.log").open("xb") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-m",
                    "novelty_harness.web.macos_child",
                    str(recipe_path),
                ],
                cwd=cwd,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                pass_fds=(lease_read, ready_write, ack_read, lock_fd),
                start_new_session=True,
            )
            for fd in (lease_read, ready_write, ack_read):
                os.close(fd)
                descriptors.remove(fd)
            os.set_blocking(ready_read, False)
            while True:
                # Only this raw waitpid path reaps. Popen.poll/wait are never used.
                try:
                    waited, status = os.waitpid(process.pid, os.WNOHANG)
                except ChildProcessError:
                    ownership_lost = True
                    process.returncode = 255  # Prevent Popen.__del__ becoming another reaper.
                    error = "WORKER_OWNERSHIP_LOST"
                    break
                now = time.monotonic()
                timed_out = timed_out or now - started >= timeout_seconds
                if waited:
                    exit_code = os.waitstatus_to_exitcode(status)
                    process.returncode = exit_code
                    break  # Never signal after this point.
                if not ready and error is None and not timed_out and not stopped:
                    try:
                        part = os.read(ready_read, 1024)
                    except BlockingIOError:
                        part = None
                    if part is not None:
                        buffer += part
                        if len(buffer) > 1024 or not part:
                            error = "WORKER_BOOTSTRAP_FAILED"
                        elif b"\n" in buffer:
                            try:
                                observed = json.loads(buffer)
                                expected = {
                                    "pid": process.pid,
                                    "policy": "darwin-no-descendants-v1",
                                    "binary_sha256": binary_hash,
                                    "lock_device": identity.st_dev,
                                    "lock_inode": identity.st_ino,
                                }
                                if observed != expected:
                                    raise ValueError("ready identity mismatch")
                                ready = True
                                atomic_json(
                                    directory / "ready.json", cast(dict[str, JsonValue], observed)
                                )
                                # Persistence and signal delivery can cross the
                                # boundary. Recheck at the actual dispatch point.
                                now = time.monotonic()
                                timed_out = timed_out or now - started >= timeout_seconds
                                if not timed_out and not stopped and error is None:
                                    os.write(ack_write, b"G")
                                    dispatched = True
                                    os.close(ack_write)
                                    descriptors.remove(ack_write)
                            except (ValueError, OSError):
                                error = "WORKER_BOOTSTRAP_FAILED"
                if timed_out or stopped or error is not None:
                    cleanup_started = now if cleanup_started is None else cleanup_started
                    if not termination_sent:
                        os.kill(process.pid, signal.SIGTERM)
                        termination_sent = True
                    elif now - cleanup_started >= 0.5 and not kill_sent:
                        os.kill(process.pid, signal.SIGKILL)
                        kill_sent = True
                    if now - cleanup_started >= 5:
                        error = "WORKER_CLEANUP_INCOMPLETE"
                        break
                time.sleep(0.01)
    except Exception:
        # Closing the sole lease writer terminates this exact native child without
        # PID signalling. Unknown exit/reap remains fenced and cannot claim success.
        error = "WORKER_SUPERVISOR_FAILED"
    finally:
        for fd in descriptors:
            os.close(fd)
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    cleanup_complete = exit_code is not None and not ownership_lost
    if not cleanup_complete:
        error = error or "WORKER_CLEANUP_INCOMPLETE"
    elif timed_out:
        error = "ASSESSMENT_DEADLINE"
    elif stopped:
        error = "WORKER_INTERRUPTED"
    elif not ready or not dispatched:
        error = error or "WORKER_BOOTSTRAP_FAILED"
    elif exit_code != 0:
        error = error or "ASSESSMENT_OPERATION_FAILED"
    value: dict[str, JsonValue] | None = None
    if error is None:
        if module == "novelty_harness.web.worker":
            value = _read_worker_result(directory)
            if value is None:
                error = "WORKER_RESULT_INVALID"
        else:
            value = {"pytest_exit_code": exit_code}
    outcome = OwnedResult(exit_code, timed_out, cleanup_complete, value, error)
    payload = cast(dict[str, JsonValue], asdict(outcome))
    payload.update(
        {
            "native_binary_sha256": binary_hash,
            "elapsed_seconds": time.monotonic() - started,
            "timeout_seconds": timeout_seconds,
            "fence_path": str(fence),
            "ready_handshake": ready,
            "dispatch_authorized": dispatched,
            "platform": "darwin",
        }
    )
    atomic_json(receipt, payload)
    if cleanup_complete:
        fence.unlink()
    return outcome
