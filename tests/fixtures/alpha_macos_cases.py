"""Explicit native supervisor probes. Not part of the normal product test inventory."""

import ctypes
import os
import time
from pathlib import Path

import pytest


def test_control_success():
    assert 2 + 2 == 4


def test_control_failure():
    raise AssertionError("Intended native supervisor failure control")


def test_control_timeout():
    time.sleep(10)


def test_control_gil():
    Path(os.environ["NOVCHECK_PROBE_READY"]).write_text(str(os.getpid()))
    ctypes.PyDLL(None).sleep(10)


def test_control_no_descendants():
    with pytest.raises(PermissionError):
        os.fork()
    with pytest.raises(PermissionError):
        os.posix_spawn("/bin/true", ["/bin/true"], {})


def test_control_resists_term():
    import signal

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(10)
