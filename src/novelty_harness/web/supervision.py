"""Dedicated Linux assessment supervisor: finite lifetime, inherited admission lock.

Call only in the fresh worker-supervisor process, never in the HTTP server or a
shared process. The operation is application code, never supplied user/model code.
No memory observation or limit participates in execution.
"""

import ctypes
import json
import math
import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from novelty_harness.web.jobs import atomic_json


@dataclass(frozen=True, slots=True)
class OwnedResult:
    exit_code: int | None
    timed_out: bool
    cleanup_complete: bool
    result: dict[str, JsonValue] | None
    error_code: str | None


def validate_deadline(seconds: float) -> None:
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("assessment deadline must be finite and positive")


def _children() -> tuple[int, ...]:
    return tuple(
        int(value) for value in Path(f"/proc/self/task/{os.getpid()}/children").read_text().split()
    )


def run_owned_operation(
    operation: Callable[[], dict[str, JsonValue]],
    *,
    directory: Path,
    lock_fd: int,
    timeout_seconds: float,
) -> OwnedResult:
    validate_deadline(timeout_seconds)
    if sys.platform != "linux" or _children():
        raise RuntimeError("use a fresh dedicated Linux supervisor")
    os.fstat(lock_fd)  # Admission must already be owned before launching a child.
    candidate = directory / "worker-result.json"
    receipt = directory / "supervision.json"
    if candidate.exists() or receipt.exists():
        raise ValueError("a completed or interrupted operation cannot be overwritten")
    fence = directory.parent / "execution.blocked"
    if fence.exists():
        current = json.loads(fence.read_text())
        if current.get("job_id") != directory.name:
            raise BlockingIOError("another operation requires reconciliation")
    else:
        atomic_json(fence, {"job_id": directory.name})
    library = ctypes.CDLL(None, use_errno=True)
    library.prctl.argtypes = [ctypes.c_int, *([ctypes.c_ulong] * 4)]
    library.prctl.restype = ctypes.c_int
    previous = ctypes.c_int()
    if library.prctl(37, ctypes.addressof(previous), 0, 0, 0) != 0:
        raise OSError("could not read dedicated subreaper state")
    if library.prctl(36, 1, 0, 0, 0) != 0:
        raise OSError("could not establish dedicated subreaper")
    stopped = False

    def stop(signum: int, frame: object) -> None:
        nonlocal stopped
        stopped = True

    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    supervisor = os.getpid()
    started = time.monotonic()
    child = os.fork()
    if child == 0:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.setsid()
        # If this independent watchdog dies, its direct workload must not keep
        # making model calls. The inherited lock/fence also prevents new admission.
        if library.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != supervisor:
            os._exit(1)
        try:
            payload = operation()
            atomic_json(candidate, payload)
        except BaseException as error:
            atomic_json(
                directory / "worker-failure.json",
                {
                    "error_code": "ASSESSMENT_OPERATION_FAILED",
                    "exception_type": type(error).__name__,
                },
            )
            os._exit(1)
        os._exit(0)
    exit_code: int | None = None
    timed_out = False
    cleanup_started: float | None = None
    cleanup_complete = False
    descendants_after_exit = False
    try:
        while True:
            now = time.monotonic()
            if exit_code is None:
                waited, status = os.waitpid(child, os.WNOHANG)
                if waited:
                    exit_code = os.waitstatus_to_exitcode(status)
            timed_out = timed_out or now - started >= timeout_seconds
            if timed_out or stopped or exit_code is not None:
                cleanup_started = cleanup_started if cleanup_started is not None else now
                children = _children()
                if exit_code is not None and children:
                    descendants_after_exit = True
                for pid in children:
                    # All PIDs here are our kernel-owned direct/adopted children.
                    # We alone reap them, so an unreaped PID cannot be reused.
                    try:
                        os.kill(
                            pid, signal.SIGKILL if now - cleanup_started >= 0.5 else signal.SIGTERM
                        )
                    except ProcessLookupError:
                        pass
                    try:
                        waited, status = os.waitpid(pid, os.WNOHANG)
                    except ChildProcessError:
                        continue
                    if waited == child:
                        exit_code = os.waitstatus_to_exitcode(status)
                if exit_code is not None and not _children():
                    cleanup_complete = True
                    break
                if now - cleanup_started > 5:
                    break
            time.sleep(0.01)
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
        if cleanup_complete:
            library.prctl(36, previous.value, 0, 0, 0)
    value: dict[str, JsonValue] | None = None
    error_code: str | None = None
    if not cleanup_complete:
        error_code = "WORKER_CLEANUP_INCOMPLETE"
    elif timed_out:
        error_code = "ASSESSMENT_DEADLINE"
    elif stopped:
        error_code = "WORKER_INTERRUPTED"
    elif exit_code != 0:
        error_code = "ASSESSMENT_OPERATION_FAILED"
    elif descendants_after_exit:
        error_code = "DESCENDANTS_AFTER_EXIT"
    elif candidate.exists():
        parsed: object = json.loads(candidate.read_text())
        if isinstance(parsed, dict):
            value = cast(dict[str, JsonValue], parsed)
        else:
            error_code = "WORKER_RESULT_INVALID"
    else:
        error_code = "WORKER_RESULT_MISSING"
    outcome = OwnedResult(exit_code, timed_out, cleanup_complete, value, error_code)
    atomic_json(receipt, cast(dict[str, JsonValue], asdict(outcome)))
    if cleanup_complete:
        # A hard-crash fence remains until confirmed cleanup; no restart clears it.
        fence.unlink(missing_ok=True)
    return outcome
