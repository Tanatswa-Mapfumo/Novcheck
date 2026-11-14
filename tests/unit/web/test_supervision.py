"""Real dedicated worker lifetime controls; never execute user/model code."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


def run_operation(tmp_path, operation, *, timeout=2):
    assert importlib.util.find_spec("novelty_harness.web.supervision") is not None, (
        "The approved independent assessment supervisor is not implemented"
    )
    directory = tmp_path / "job"
    directory.mkdir()
    script = f"""
from pathlib import Path
import os,fcntl,json,time,signal
from dataclasses import asdict
from novelty_harness.web.supervision import run_owned_operation
directory=Path({str(directory)!r})
fd=os.open(directory.parent/'execution.lock',os.O_CREAT|os.O_RDWR,0o600)
fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
def operation():
{operation}
result=run_owned_operation(operation,directory=directory,lock_fd=fd,timeout_seconds={timeout!r})
(directory/'observed.json').write_text(json.dumps(asdict(result)))
os.close(fd)
"""
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode()
    return json.loads((directory / "observed.json").read_text()), directory


def test_actual_result_exit_and_cleanup_are_required(tmp_path):
    result, directory = run_operation(tmp_path, '    return {"boundary_value": "finished"}')
    assert result["exit_code"] == 0 and result["cleanup_complete"]
    assert not result["timed_out"]
    assert result["result"] == {"boundary_value": "finished"}
    assert not (directory.parent / "execution.blocked").exists()


def test_actual_operation_failure_never_becomes_success_or_leaks_prose(tmp_path):
    result, directory = run_operation(tmp_path, '    raise ValueError("private-key-do-not-log")')
    assert result["exit_code"] != 0 and result["cleanup_complete"]
    assert result["result"] is None
    assert "private-key-do-not-log" not in "".join(p.read_text() for p in directory.glob("*.json"))


def test_deadline_reaps_root_and_resistant_escaped_descendant(tmp_path):
    operation = """    child=os.fork()
    if child==0:
        os.setsid()
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        (directory/'escaped.pid').write_text(str(os.getpid()))
        time.sleep(60)
        os._exit(0)
    time.sleep(60)
    return {}"""
    result, directory = run_operation(tmp_path, operation, timeout=0.15)
    assert result["timed_out"] and result["cleanup_complete"]
    assert result["result"] is None
    pid = int((directory / "escaped.pid").read_text())
    assert not Path(f"/proc/{pid}").exists()


def test_success_with_surviving_descendant_is_not_a_successful_operation(tmp_path):
    operation = """    child=os.fork()
    if child==0:
        time.sleep(60)
        os._exit(0)
    return {"boundary_value":"not-success"}"""
    result, _ = run_operation(tmp_path, operation)
    assert result["cleanup_complete"]
    assert result["result"] is None
    assert result["error_code"] == "DESCENDANTS_AFTER_EXIT"


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_invalid_deadline_cannot_disable_supervision(tmp_path, timeout):
    assert importlib.util.find_spec("novelty_harness.web.supervision") is not None, (
        "The approved independent assessment supervisor is not implemented"
    )
    from novelty_harness.web.supervision import validate_deadline

    with pytest.raises(ValueError):
        validate_deadline(timeout)
