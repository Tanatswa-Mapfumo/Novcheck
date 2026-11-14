"""Native macOS guard controls; child programs are fixed test code, not user input."""

import importlib.util
import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Darwin native guard owner")


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    assert importlib.util.find_spec("novelty_harness.web.macos_guard") is not None, (
        "The private alpha macOS guard is not implemented"
    )
    from novelty_harness.web.macos_guard import build_native_guard

    return build_native_guard(tmp_path_factory.mktemp("native-guard"))


def child_program(library, descriptor, body):
    return f"""
import ctypes,os,sys,time
guard=ctypes.CDLL({str(library)!r})
guard.novcheck_guard_install.argtypes=[ctypes.c_int]
guard.novcheck_guard_install.restype=ctypes.c_int
assert guard.novcheck_guard_install({descriptor})==0
assert guard.novcheck_guard_is_ready()==1
{body}
"""


@pytest.mark.parametrize(
    "operation",
    [
        "os.fork()",
        "os.execv(sys.executable,[sys.executable,'-c','pass'])",
        "os.posix_spawn(sys.executable,[sys.executable,'-c','pass'],{})",
    ],
)
def test_native_policy_denies_fork_exec_and_posix_spawn(library, operation):
    read_fd, write_fd = os.pipe()
    try:
        body = f"""try:
    {operation}
except PermissionError:
    print('NATIVE_OPERATION_DENIED')
else:
    raise SystemExit('Operation was unexpectedly permitted')"""
        result = subprocess.run(
            [sys.executable, "-I", "-c", child_program(library, read_fd, body)],
            pass_fds=(read_fd,),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "NATIVE_OPERATION_DENIED"
    finally:
        os.close(read_fd)
        os.close(write_fd)


def test_parent_lease_ends_work_while_python_holds_the_gil(library):
    read_fd, write_fd = os.pipe()
    code = child_program(
        library,
        read_fd,
        "print('GUARD_READY',flush=True)\nctypes.PyDLL(None).sleep(10)\nprint('UNSAFE_COMPLETION')",
    )
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", code],
        pass_fds=(read_fd,),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    os.close(read_fd)
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "GUARD_READY"
        started = time.monotonic()
        os.close(write_fd)
        write_fd = -1
        stdout, stderr = process.communicate(timeout=2)
        assert process.returncode == 71, stderr
        assert time.monotonic() - started < 2
        assert "UNSAFE_COMPLETION" not in stdout
    finally:
        if write_fd != -1:
            os.close(write_fd)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=2)


def test_invalid_lease_fails_before_guard_ready(library):
    code = f"""
import ctypes
guard=ctypes.CDLL({str(library)!r})
guard.novcheck_guard_install.argtypes=[ctypes.c_int]
guard.novcheck_guard_install.restype=ctypes.c_int
assert guard.novcheck_guard_install(-1)!=0
assert guard.novcheck_guard_is_ready()==0
"""
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=5)
    assert result.returncode == 0, result.stderr.decode()
