"""Source-bound Darwin evidence joins; tiny fixed probes, no native report claims."""

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SUCCESS = "tests/fixtures/alpha_macos_cases.py::test_control_success"
FAILURE = "tests/fixtures/alpha_macos_cases.py::test_control_failure"
pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Darwin batch runner owner")


@pytest.fixture(scope="module", autouse=True)
def admission_descriptor():
    if "NOVCHECK_TEST_ADMISSION_FD" in os.environ:
        yield
        return
    descriptor = os.open(ROOT / ".git/novcheck-resource.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.environ["NOVCHECK_TEST_ADMISSION_FD"] = str(descriptor)
        yield
    finally:
        os.environ.pop("NOVCHECK_TEST_ADMISSION_FD", None)
        os.close(descriptor)


@pytest.fixture(scope="module")
def runner():
    assert importlib.util.find_spec("scripts.recovery.macos_batches") is not None, (
        "The source-bound Darwin manifest runner is not implemented"
    )
    from scripts.recovery import macos_batches

    return macos_batches


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    from novelty_harness.web.macos_guard import build_native_guard

    return build_native_guard(tmp_path_factory.mktemp("batch-native"))


def invoke(tmp_path, library, nodes, *, collect, expected_code=0):
    output = tmp_path / ("collection" if collect else "run")
    admission = int(os.environ["NOVCHECK_TEST_ADMISSION_FD"])
    script = f"""
import sys
sys.path.insert(0,{str(ROOT)!r})
from pathlib import Path
from scripts.recovery.macos_batches import execute
execute(cwd=Path({str(ROOT)!r}), directory=Path({str(output)!r}),
    native_library=Path({str(library)!r}), nodes={nodes!r},
    collect_only={collect!r}, timeout_seconds=5, lock_fd={admission})
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script],
        capture_output=True,
        timeout=12,
        pass_fds=(admission,),
    )
    assert result.returncode == expected_code, result.stderr.decode()
    return output / "batch.json"


def test_exact_actual_phases_and_source_environment_are_required(tmp_path, runner, library):
    path = invoke(tmp_path, library, [SUCCESS], collect=False)
    receipt = runner.verify_receipt(path, cwd=ROOT, native_library=library)
    assert receipt["state"] == "PASSED"
    assert receipt["accounting"]["passed"] == [SUCCESS]
    assert receipt["accounting"]["subtest_count"] == 0
    assert receipt["supervision"]["exit_code"] == 0
    assert receipt["supervision"]["cleanup_complete"]
    assert receipt["platform"] == "darwin"
    assert receipt["memory_policy"] == "unrestricted-no-observer"
    assert receipt["source"]["files"]["uv.lock"]["sha256"]
    assert receipt["source"]["sqlite_version"]
    assert receipt["configuration"]["plugin_policy"] == "explicit-socket-asyncio-v1"
    assert receipt["formal_acceptance"] is False


def test_collection_is_inventory_only_and_cannot_claim_a_test_pass(tmp_path, runner, library):
    path = invoke(tmp_path, library, [SUCCESS], collect=True)
    receipt = runner.verify_receipt(path, cwd=ROOT, native_library=library)
    assert receipt["state"] == "COLLECTED" and receipt["selected_nodes"] == [SUCCESS]
    assert receipt["accounting"] is None
    assert receipt["network_exclusions"] == []
    assert receipt["readiness"] is False


def test_actual_nonzero_exit_cannot_be_certified_by_editing_a_label(tmp_path, runner, library):
    path = invoke(tmp_path, library, [FAILURE], collect=False)
    receipt = json.loads(path.read_text())
    assert receipt["state"] == "INCOMPLETE"
    assert receipt["supervision"]["exit_code"] == 1
    assert receipt["supervision"]["cleanup_complete"]
    receipt["state"] = "PASSED"
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError):
        runner.verify_receipt(path, cwd=ROOT, native_library=library)


@pytest.mark.parametrize(
    "corruption", ["node", "phase", "log", "source", "command", "guard", "deadline"]
)
def test_reopened_evidence_rejects_corruption(tmp_path, runner, library, corruption):
    path = invoke(tmp_path, library, [SUCCESS], collect=False)
    receipt = json.loads(path.read_text())
    if corruption == "node":
        receipt["selected_nodes"] = [FAILURE]
    elif corruption == "phase":
        events = path.parent / "pytest.jsonl"
        lines = [json.loads(line) for line in events.read_text().splitlines()]
        lines = [row for row in lines if row.get("when") != "teardown"]
        events.write_text("".join(json.dumps(row) + "\n" for row in lines))
        receipt["evidence"]["events"]["sha256"] = runner.digest_file(events)
    elif corruption == "log":
        (path.parent / "worker.log").write_text("modified")
    elif corruption == "source":
        receipt["source"]["source_tree_sha256"] = "0" * 64
    elif corruption == "command":
        receipt["command"][0] = "/different/python"
    elif corruption == "deadline":
        receipt["timeout_seconds"] = 600
    else:
        guard = path.parent / "supervision.json"
        payload = json.loads(guard.read_text())
        payload["cleanup_complete"] = False
        guard.write_text(json.dumps(payload))
        receipt["evidence"]["supervision"]["sha256"] = runner.digest_file(guard)
        receipt["supervision"] = payload
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError):
        runner.verify_receipt(path, cwd=ROOT, native_library=library)


def test_crash_fence_cannot_be_bypassed_by_another_output_parent(tmp_path, runner, library):
    fence = ROOT / ".git/novcheck-macos-execution.blocked"
    with fence.open("x") as stream:
        stream.write('{"job_id":"preserved-crash"}')
    try:
        for parent in (tmp_path / "first", tmp_path / "other-parent"):
            path = invoke(parent, library, [SUCCESS], collect=False, expected_code=1)
            assert not (path.parent / "bootstrap.json").exists()
            assert not (path.parent / "pytest.jsonl").exists()
        assert fence.read_text() == '{"job_id":"preserved-crash"}'
    finally:
        fence.unlink()


def test_inventory_source_is_rechecked_under_admission_before_dispatch(
    tmp_path, runner, library, monkeypatch
):
    path = invoke(tmp_path, library, [SUCCESS.split("::")[0]], collect=True)
    original_verify = runner.verify_receipt

    def validate_then_change(*args, **kwargs):
        inventory = original_verify(*args, **kwargs)
        changed = dict(inventory["source"], source_tree_sha256="0" * 64)
        monkeypatch.setattr(runner, "source_identity", lambda *args: changed)
        return inventory

    monkeypatch.setattr(runner, "verify_receipt", validate_then_change)
    monkeypatch.setattr(
        runner,
        "_admission",
        lambda *args: nullcontext(int(os.environ["NOVCHECK_TEST_ADMISSION_FD"])),
    )

    def unsafe_dispatch(*args, **kwargs):
        raise AssertionError("stale inventory reached operation dispatch")

    monkeypatch.setattr(runner, "run_guarded_module", unsafe_dispatch)
    output = tmp_path / "must-not-dispatch"
    with pytest.raises(ValueError, match="inventory source"):
        runner.run_batch(
            path,
            cwd=ROOT,
            directory=output,
            native_library=library,
            owner=SUCCESS.split("::")[0],
            timeout_seconds=5,
        )
    assert not output.exists()


def test_stale_inventory_cannot_dispatch_a_batch(tmp_path, runner, library):
    path = invoke(tmp_path, library, [SUCCESS], collect=True)
    receipt = json.loads(path.read_text())
    receipt["source"]["source_tree_sha256"] = "0" * 64
    path.write_text(json.dumps(receipt))
    output = tmp_path / "must-not-launch"
    with pytest.raises(ValueError):
        runner.run_batch(
            path,
            cwd=ROOT,
            directory=output,
            native_library=library,
            owner=SUCCESS.split("::")[0],
            timeout_seconds=5,
        )
    assert not output.exists()


def test_foreign_or_partial_owner_is_not_accepted(tmp_path, runner, library):
    path = invoke(tmp_path, library, [SUCCESS], collect=True)
    # This small collection omitted the remaining probe owner nodes. An owner
    # execution requires a collection made with the complete owner selector.
    with pytest.raises(ValueError):
        runner.run_batch(
            path,
            cwd=ROOT,
            directory=tmp_path / "partial",
            native_library=library,
            owner=SUCCESS.split("::")[0],
            timeout_seconds=5,
        )
    assert not (tmp_path / "partial").exists()


def test_ambient_unsafe_pytest_configuration_is_not_inherited(tmp_path, runner, library):
    previous = os.environ.get("PYTEST_ADDOPTS")
    os.environ["PYTEST_ADDOPTS"] = "--force-enable-socket"
    try:
        path = invoke(tmp_path, library, [SUCCESS], collect=False)
    finally:
        if previous is None:
            os.environ.pop("PYTEST_ADDOPTS", None)
        else:
            os.environ["PYTEST_ADDOPTS"] = previous
    receipt = runner.verify_receipt(path, cwd=ROOT, native_library=library)
    assert receipt["configuration"]["marker_policy"] == "not network"
