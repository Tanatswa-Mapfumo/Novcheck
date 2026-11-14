"""Actual native child exit, deadline and ownership controls on macOS."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Darwin execution owner")
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    from novelty_harness.web.macos_guard import build_native_guard

    return build_native_guard(tmp_path_factory.mktemp("native-owner"))


def recipe(tmp_path, library, selector, timeout=5, prefix=""):
    assert importlib.util.find_spec("novelty_harness.web.macos_supervision") is not None, (
        "The reviewed macOS command supervisor is not implemented"
    )
    directory = tmp_path / "job"
    directory.mkdir()
    job = directory / "job.json"
    job.write_text(
        json.dumps(
            {
                "nodes": ["tests/fixtures/alpha_macos_cases.py::" + selector],
                "collect_only": False,
                "events_path": str(directory / "pytest.jsonl"),
            }
        )
    )
    script = f"""
import os,fcntl,json,signal
from pathlib import Path
from dataclasses import asdict
from novelty_harness.web.macos_supervision import run_guarded_module
directory=Path({str(directory)!r})
fd=os.open(directory.parent/'execution.lock',os.O_CREAT|os.O_RDWR,0o600)
fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
{prefix}
result=run_guarded_module('scripts.recovery.pytest_child',({str(job)!r},),
    cwd=Path({str(ROOT)!r}),directory=directory,lock_fd=fd,
    native_library=Path({str(library)!r}),timeout_seconds={timeout!r})
(directory/'observed.json').write_text(json.dumps(asdict(result)))
os.close(fd)
"""
    return directory, script


def execute(tmp_path, library, selector, timeout=5, prefix=""):
    directory, script = recipe(tmp_path, library, selector, timeout, prefix)
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr.decode()
    return json.loads((directory / "observed.json").read_text()), directory


@pytest.mark.parametrize("selector", ["test_control_success", "test_control_no_descendants"])
def test_fresh_native_execution_has_ready_handshake_actual_exit_and_cleanup(
    tmp_path, library, selector
):
    result, directory = execute(tmp_path, library, selector)
    assert result["exit_code"] == 0 and result["cleanup_complete"]
    assert result["error_code"] is None and not result["timed_out"]
    assert (directory / "ready.json").is_file()
    assert not (directory.parent / "execution.blocked").exists()


def test_actual_pytest_failure_is_a_functional_failure(tmp_path, library):
    result, _ = execute(tmp_path, library, "test_control_failure")
    assert result["exit_code"] == 1 and result["cleanup_complete"]
    assert result["error_code"] == "ASSESSMENT_OPERATION_FAILED"


@pytest.mark.parametrize("selector", ["test_control_timeout", "test_control_resists_term"])
def test_deadline_cleans_actual_child_including_term_resistance(tmp_path, library, selector):
    result, directory = execute(tmp_path, library, selector, timeout=1)
    assert result["timed_out"] and result["cleanup_complete"]
    assert result["exit_code"] in {-15, -9}
    assert result["error_code"] == "ASSESSMENT_DEADLINE"
    assert not (directory.parent / "execution.blocked").exists()


def test_inherited_sigchld_ignore_cannot_fabricate_an_exit_code(tmp_path, library):
    result, _ = execute(
        tmp_path,
        library,
        "test_control_success",
        prefix="signal.signal(signal.SIGCHLD,signal.SIG_IGN)",
    )
    assert result["exit_code"] == 0 and result["cleanup_complete"]


def test_lost_reaping_ownership_preserves_fence_and_never_signals_pid(tmp_path, library):
    prefix = """original_wait=os.waitpid
def lose_ownership(pid,options):
    waited,status=original_wait(pid,options)
    if waited:
        raise ChildProcessError('deliberate competing reaper')
    return waited,status
os.waitpid=lose_ownership
def unsafe_signal(*args):
    raise AssertionError('must never signal a reaped PID')
os.kill=unsafe_signal"""
    result, directory = execute(tmp_path, library, "test_control_success", prefix=prefix)
    assert result["error_code"] == "WORKER_OWNERSHIP_LOST"
    assert result["exit_code"] is None and not result["cleanup_complete"]
    assert (directory.parent / "execution.blocked").exists()


def assert_no_dispatch(directory):
    assert not (directory / "pytest.jsonl").exists()


def test_deadline_rechecked_after_ready_persistence_before_dispatch(tmp_path, library):
    prefix = """import novelty_harness.web.macos_supervision as owner
original_atomic=owner.atomic_json
original_clock=owner.time.monotonic
expired=False
def clock():
    return original_clock()+(10 if expired else 0)
def persist(path,value):
    global expired
    original_atomic(path,value)
    if path.name=='ready.json':
        expired=True
owner.atomic_json=persist
owner.time.monotonic=clock
original_write=os.write
def observe_ack(fd,value):
    if value==b'G':
        (directory/'ack-observed').touch()
    return original_write(fd,value)
os.write=observe_ack"""
    result, directory = execute(tmp_path, library, "test_control_success", prefix=prefix)
    assert result["timed_out"] and result["cleanup_complete"]
    assert result["error_code"] == "ASSESSMENT_DEADLINE"
    assert not (directory / "ack-observed").exists()
    assert_no_dispatch(directory)


def test_cancellation_rechecked_after_ready_persistence_before_dispatch(tmp_path, library):
    prefix = """import novelty_harness.web.macos_supervision as owner
original_atomic=owner.atomic_json
def persist(path,value):
    original_atomic(path,value)
    if path.name=='ready.json':
        os.kill(os.getpid(),signal.SIGTERM)
owner.atomic_json=persist
original_write=os.write
def observe_ack(fd,value):
    if value==b'G':
        (directory/'ack-observed').touch()
    return original_write(fd,value)
os.write=observe_ack"""
    result, directory = execute(tmp_path, library, "test_control_success", prefix=prefix)
    assert result["cleanup_complete"] and result["error_code"] == "WORKER_INTERRUPTED"
    assert not (directory / "ack-observed").exists()
    assert_no_dispatch(directory)


def test_exit_observed_after_deadline_cannot_succeed(tmp_path, library):
    prefix = """import novelty_harness.web.macos_supervision as owner
original_wait=os.waitpid
original_clock=owner.time.monotonic
expired=False
def clock():
    return original_clock()+(10 if expired else 0)
def late_observation(pid,options):
    global expired
    waited,status=original_wait(pid,options)
    if waited:
        expired=True
    return waited,status
os.waitpid=late_observation
owner.time.monotonic=clock"""
    result, directory = execute(tmp_path, library, "test_control_success", prefix=prefix)
    assert result["exit_code"] == 0 and result["cleanup_complete"]
    assert result["timed_out"] and result["error_code"] == "ASSESSMENT_DEADLINE"
    assert result["result"] is None
    assert not (directory.parent / "execution.blocked").exists()


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_invalid_deadline_does_not_launch_or_create_a_fence(tmp_path, library, timeout):
    from novelty_harness.web.macos_supervision import run_guarded_module

    descriptor = os.open(tmp_path / "execution.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        with pytest.raises(ValueError, match="finite and positive"):
            run_guarded_module(
                "scripts.recovery.pytest_child",
                (),
                cwd=ROOT,
                directory=tmp_path / "job",
                lock_fd=descriptor,
                native_library=library,
                timeout_seconds=timeout,
            )
        assert not (tmp_path / "execution.blocked").exists()
        assert not (tmp_path / "job").exists()
    finally:
        os.close(descriptor)


def test_unwired_live_worker_is_rejected_before_launch(tmp_path, library):
    from novelty_harness.web.macos_supervision import run_guarded_module

    descriptor = os.open(tmp_path / "execution.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        with pytest.raises(ValueError, match="not allowed"):
            run_guarded_module(
                "novelty_harness.web.worker",
                (),
                cwd=ROOT,
                directory=tmp_path / "job",
                lock_fd=descriptor,
                native_library=library,
                timeout_seconds=5,
            )
        assert not (tmp_path / "execution.blocked").exists()
    finally:
        os.close(descriptor)


@pytest.mark.parametrize("fault", ["setup", "ready", "ack"])
def test_setup_and_protocol_failures_never_dispatch_operation(tmp_path, library, fault):
    prefixes = {
        "setup": """import novelty_harness.web.macos_supervision as owner
original_atomic=owner.atomic_json
def persist(path,value):
    if path.name=='bootstrap.json':
        value['lease_fd']=value['ready_fd']
    original_atomic(path,value)
owner.atomic_json=persist""",
        "ready": """original_read=os.read
def corrupt_ready(fd,size):
    value=original_read(fd,size)
    return b'not-json\\n' if b'policy' in value else value
os.read=corrupt_ready""",
        "ack": """original_write=os.write
def corrupt_ack(fd,value):
    return original_write(fd,b'X' if value==b'G' else value)
os.write=corrupt_ack""",
    }
    result, directory = execute(tmp_path, library, "test_control_success", prefix=prefixes[fault])
    assert result["cleanup_complete"] and result["error_code"] is not None
    assert result["result"] is None
    assert_no_dispatch(directory)
    receipt = json.loads((directory / "supervision.json").read_text())
    assert receipt["exit_code"] == result["exit_code"]
    assert receipt["cleanup_complete"]
    assert not (directory.parent / "execution.blocked").exists()


def test_actual_cancellation_and_exclusion_while_worker_is_alive(tmp_path, library):
    import fcntl

    directory, script = recipe(tmp_path, library, "test_control_gil")
    marker = directory / "gil-held"
    environment = os.environ.copy()
    environment["NOVCHECK_PROBE_READY"] = str(marker)
    supervisor = subprocess.Popen(
        [sys.executable, "-I", "-c", script],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        limit = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < limit:
            time.sleep(0.02)
        assert marker.exists(), "operation never reached actual held-GIL phase"
        descriptor = os.open(directory.parent / "execution.lock", os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(descriptor)
        supervisor.send_signal(signal.SIGTERM)
        stdout, stderr = supervisor.communicate(timeout=3)
        assert supervisor.returncode == 0, (stdout, stderr)
        result = json.loads((directory / "observed.json").read_text())
        assert result["cleanup_complete"] and result["exit_code"] == -signal.SIGTERM
        assert result["error_code"] == "WORKER_INTERRUPTED"
        assert not (directory.parent / "execution.blocked").exists()
    finally:
        if supervisor.poll() is None:
            supervisor.kill()
        supervisor.wait(timeout=2)


def test_persistent_crash_fence_refuses_restart_without_dispatch(tmp_path, library):
    fence = tmp_path / "execution.blocked"
    fence.write_text('{"job_id":"preserved-crash"}')
    directory, script = recipe(tmp_path, library, "test_control_success")
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, timeout=5)
    assert result.returncode != 0
    assert b"FileExistsError" in result.stderr
    assert fence.read_text() == '{"job_id":"preserved-crash"}'
    assert not (directory / "bootstrap.json").exists()
    assert_no_dispatch(directory)


def test_hard_supervisor_death_releases_actual_worker_lock_despite_held_gil(tmp_path, library):
    import fcntl

    directory, script = recipe(tmp_path, library, "test_control_gil")
    marker = directory / "gil-held"
    environment = os.environ.copy()
    environment["NOVCHECK_PROBE_READY"] = str(marker)
    supervisor = subprocess.Popen([sys.executable, "-I", "-c", script], env=environment)
    try:
        limit = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < limit:
            time.sleep(0.02)
        assert marker.exists(), "operation never reached actual held-GIL phase"
        supervisor.kill()
        supervisor.wait(timeout=2)
        started = time.monotonic()
        descriptor = os.open(directory.parent / "execution.lock", os.O_RDWR)
        try:
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    assert time.monotonic() - started < 2
                    time.sleep(0.02)
        finally:
            os.close(descriptor)
        assert (directory.parent / "execution.blocked").exists()
    finally:
        if supervisor.poll() is None:
            supervisor.kill()
        supervisor.wait(timeout=2)
