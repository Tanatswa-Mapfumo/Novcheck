"""Trusted fresh-interpreter bootstrap; operation dispatch follows native setup and ACK."""

import ctypes
import fcntl
import json
import os
import runpy
import signal
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from novelty_harness.web.macos_guard import verify_native_guard

BootstrapModule = Literal["scripts.recovery.pytest_child", "novelty_harness.web.worker"]


class MacBootstrapRecipe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    module: BootstrapModule
    arguments: tuple[str, ...]
    native_library: Path
    binary_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    lease_fd: int = Field(ge=0)
    ready_fd: int = Field(ge=0)
    ack_fd: int = Field(ge=0)
    lock_fd: int = Field(ge=0)


def main() -> int:
    try:
        recipe = MacBootstrapRecipe.model_validate_json(Path(sys.argv[1]).read_bytes(), strict=True)
        if verify_native_guard(recipe.native_library) != recipe.binary_sha256:
            raise RuntimeError("native guard identity mismatch")
        guard = ctypes.CDLL(str(recipe.native_library))
        guard.novcheck_guard_install.argtypes = [ctypes.c_int]
        guard.novcheck_guard_install.restype = ctypes.c_int
        guard.novcheck_guard_is_ready.argtypes = []
        guard.novcheck_guard_is_ready.restype = ctypes.c_int
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        fcntl.flock(recipe.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = os.fstat(recipe.lock_fd)
        if guard.novcheck_guard_install(recipe.lease_fd) != 0:
            raise RuntimeError("native guard setup failed")
        if guard.novcheck_guard_is_ready() != 1:
            raise RuntimeError("native guard not ready")
        ready = (
            json.dumps(
                {
                    "pid": os.getpid(),
                    "policy": "darwin-no-descendants-v1",
                    "binary_sha256": recipe.binary_sha256,
                    "lock_device": identity.st_dev,
                    "lock_inode": identity.st_ino,
                }
            ).encode()
            + b"\n"
        )
        os.write(recipe.ready_fd, ready)
        os.close(recipe.ready_fd)
        if os.read(recipe.ack_fd, 1) != b"G":
            raise RuntimeError("owner did not authorize operation dispatch")
        os.close(recipe.ack_fd)
    except Exception:
        # Native/credential-bearing exception prose must not reach public output.
        print("MACOS_BOOTSTRAP_FAILED", file=sys.stderr)
        return 70
    sys.path.insert(0, str(Path.cwd()))
    sys.argv = [recipe.module, *recipe.arguments]
    try:
        runpy.run_module(recipe.module, run_name="__main__", alter_sys=True)
    except SystemExit as result:
        return result.code if isinstance(result.code, int) else (0 if result.code is None else 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
