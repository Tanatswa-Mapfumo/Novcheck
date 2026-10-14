"""Current execution ignores memory conditions while retaining lifecycle gates."""

import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from scripts.recovery.batch_evidence import verify_guard
from scripts.recovery.resource_guard import ResourceLimits, ResourceSample, run_guarded


@pytest.mark.parametrize("pressure", [None, 1, 2, 4])
def test_memory_conditions_never_prevent_launch_or_stop_child(tmp_path, pressure):
    marker = tmp_path / "finished"

    def observe(pid):
        return ResourceSample(
            time.monotonic(),
            100_000_000_000,
            100_000_000_000,
            100_000_000_000,
            pressure,
            0,
            100_000_000_000,
            (pid,) if pid else (),
            None,
            100_000_000_000,
            None,
            100_000_000_000,
        )

    receipt = run_guarded(
        (
            sys.executable,
            "-I",
            "-S",
            "-c",
            f"import time; time.sleep(.25); open({str(marker)!r}, 'w').write('done')",
        ),
        cwd=Path.cwd(),
        limits=ResourceLimits(timeout_seconds=3),
        output=tmp_path / "guard.json",
        collector=observe,
        lock_path=tmp_path / "lock",
    )
    assert receipt.state == "PASSED"
    assert marker.read_text() == "done"
    assert receipt.limits.policy_version == 3
    assert receipt.limits.soft_bytes == receipt.limits.hard_bytes == 0
    assert receipt.limits.min_headroom_bytes == receipt.limits.launch_headroom_bytes == 0
    assert (
        verify_guard(tmp_path / "guard.json", tmp_path / "guard.samples.jsonl")["state"] == "PASSED"
    )


@pytest.mark.parametrize("slow", [False, True])
def test_unavailable_or_slow_memory_observer_does_not_control_execution(tmp_path, slow):
    def observe(pid):
        if slow:
            time.sleep(0.21)
        raise PermissionError("memory metrics unavailable")

    receipt = run_guarded(
        (sys.executable, "-I", "-S", "-c", "pass"),
        cwd=Path.cwd(),
        limits=ResourceLimits(timeout_seconds=3),
        output=tmp_path / "guard.json",
        collector=observe,
        lock_path=tmp_path / "lock",
    )
    assert receipt.state == "PASSED"
    assert receipt.cleanup_complete
    assert (
        verify_guard(tmp_path / "guard.json", tmp_path / "guard.samples.jsonl")["state"] == "PASSED"
    )


def test_old_recipe_cannot_reenable_memory_limits(tmp_path):
    old = ResourceLimits(policy_version=2, soft_bytes=1, hard_bytes=2, min_headroom_bytes=1)
    receipt = run_guarded(
        (sys.executable, "-I", "-S", "-c", "pass"),
        cwd=Path.cwd(),
        limits=replace(old, timeout_seconds=3),
        output=tmp_path / "guard.json",
        lock_path=tmp_path / "lock",
    )
    assert receipt.state == "PASSED"
    assert receipt.limits.policy_version == 3
    assert receipt.samples == 0


def test_batch_normalizes_historical_recipe_before_dispatch(tmp_path, monkeypatch):
    from scripts.recovery import local_batches

    monkeypatch.setattr(local_batches, "execution_identity", lambda *args: ("source", "tree", {}))
    node = "tests/x.py::test_a"
    inventory = {
        "source_identity": "source",
        "source_tree_sha256": "tree",
        "expected_nodes": [node],
    }

    class Dispatched(Exception):
        pass

    def dispatch(cwd, python, directory, nodes, collect_only, limits):
        assert nodes == [node]
        assert limits.policy_version == 3
        assert limits.soft_bytes == limits.hard_bytes == limits.min_headroom_bytes == 0
        raise Dispatched

    monkeypatch.setattr(local_batches, "_dispatch", dispatch)
    with pytest.raises(Dispatched):
        local_batches.run_batch(
            Path.cwd(),
            Path(sys.executable),
            tmp_path,
            inventory=inventory,
            nodes=[node],
            limits=ResourceLimits(
                policy_version=2, soft_bytes=1, hard_bytes=2, min_headroom_bytes=1
            ),
        )


def test_sequential_plan_schedules_unmeasured_tests_and_ignores_observed_memory(
    tmp_path, monkeypatch
):
    from dataclasses import asdict

    from scripts.recovery import local_batches

    nodes = ["tests/x.py::test_a", "tests/x.py::test_b", "tests/x.py::test_c"]
    inventory = {"source_identity": "source", "expected_nodes": nodes, "configuration": {}}
    receipt = {
        "expected_nodes": nodes[:2],
        "configuration": {},
        "total_seconds": 1,
        "guard": {"peak_rss_bytes": 100_000_000_000, "peak_footprint_bytes": 100_000_000_000},
        "limits": asdict(ResourceLimits(timeout_seconds=120)),
    }
    monkeypatch.setattr(local_batches, "load_inventory", lambda *args: inventory)
    monkeypatch.setattr(local_batches, "read_json", lambda *args: receipt)
    monkeypatch.setattr(local_batches, "verify_resume", lambda *args, **kwargs: True)
    result = local_batches.plan_measured_batches(
        tmp_path / "inventory", [tmp_path / "cohort"], cwd=tmp_path, python=Path(sys.executable)
    )
    assert [node for batch in result["batches"] for node in batch["nodes"]] == nodes
    assert all(
        batch["limits"]["soft_bytes"] == batch["limits"]["hard_bytes"] == 0
        for batch in result["batches"]
    )
    assert result["state"] == "PLAN_COMPLETE"


def test_legacy_constructor_arguments_cannot_refuse_current_execution():
    limits = ResourceLimits(
        policy_version=2,
        soft_bytes=100_000_000_000,
        hard_bytes=1,
        min_headroom_bytes=-1,
        allow_warning=True,
    )
    assert limits.policy_version == 3
    assert limits.soft_bytes == limits.hard_bytes == limits.min_headroom_bytes == 0


def test_departed_process_ids_are_not_retained_for_cleanup(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts.recovery import resource_guard as guard

    class Child:
        pid = 12345
        returncode = None
        polls = 0

        def poll(self):
            self.polls += 1
            if self.polls >= 3:
                self.returncode = 0
            return self.returncode

    child = Child()
    observations = []
    cleanup = []

    def members(pid, known):
        observations.append(set(known))
        if len(observations) == 1:
            return (12345, 45678)
        if len(observations) == 2:
            return (12345,)
        assert 45678 not in known, (
            "departed descendant retained; its PID could belong to another process"
        )
        return (12345,) if len(observations) == 3 else ()

    monkeypatch.setattr(guard, "_output", lambda command: "mechanical-source")
    monkeypatch.setattr(
        guard,
        "subprocess",
        SimpleNamespace(
            check_output=lambda *args, **kwargs: b"",
            Popen=lambda *args, **kwargs: child,
            STDOUT=-2,
        ),
    )
    monkeypatch.setattr(guard, "process_tree_members", members)
    monkeypatch.setattr(guard, "_launch_owned", lambda *args, **kwargs: child)
    monkeypatch.setattr(guard, "_await_anchor_ready", lambda *args: None)
    monkeypatch.setattr(
        guard,
        "_anchor_result",
        lambda *args: {
            "cleanup_complete": True,
            "actual_returncode": child.returncode,
            "descendants_after_exit": False,
            "error": None,
        },
    )

    def synthetic_cleanup(process, grace, known):
        cleanup.append(set(known))
        if child.returncode is None:
            child.returncode = -15
        return True

    monkeypatch.setattr(guard, "_cleanup", synthetic_cleanup)
    receipt = guard.run_guarded(
        ("mechanical-child-never-executed",),
        cwd=Path.cwd(),
        limits=ResourceLimits(timeout_seconds=3),
        output=tmp_path / "guard.json",
        lock_path=tmp_path / "lock",
    )
    assert receipt.state == "PASSED"
    assert cleanup == [{12345}]


@pytest.mark.parametrize("listing", ["transient", "persistent"])
def test_transient_process_listing_timeout_does_not_terminate_test(tmp_path, monkeypatch, listing):
    import subprocess
    from types import SimpleNamespace

    from scripts.recovery import resource_guard as guard

    class Child:
        pid = 12345
        returncode = None
        polls = 0

        def poll(self):
            if listing == "persistent":
                return None
            self.polls += 1
            if self.polls >= 3:
                self.returncode = 0
            return self.returncode

    child = Child()
    observations = []
    cleanup = []

    def members(pid, known):
        observations.append(set(known))
        if listing == "persistent" or len(observations) in (1, 4):
            raise subprocess.TimeoutExpired(("ps",), 2)
        return (child.pid,) if child.returncode is None else ()

    monkeypatch.setattr(guard, "_output", lambda command: "mechanical-source")
    monkeypatch.setattr(
        guard,
        "subprocess",
        SimpleNamespace(
            check_output=lambda *args, **kwargs: b"",
            Popen=lambda *args, **kwargs: child,
            STDOUT=-2,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    monkeypatch.setattr(guard, "process_tree_members", members)
    monkeypatch.setattr(guard, "_launch_owned", lambda *args, **kwargs: child)
    monkeypatch.setattr(guard, "_await_anchor_ready", lambda *args: None)
    monkeypatch.setattr(
        guard,
        "_anchor_result",
        lambda *args: {
            "cleanup_complete": True,
            "actual_returncode": child.returncode,
            "descendants_after_exit": False,
            "error": None,
        },
    )

    def synthetic_cleanup(process, grace, known):
        cleanup.append(set(known))
        if child.returncode is None:
            child.returncode = -15
        return True

    monkeypatch.setattr(guard, "_cleanup", synthetic_cleanup)
    receipt = guard.run_guarded(
        ("mechanical-child-never-executed",),
        cwd=Path.cwd(),
        limits=ResourceLimits(timeout_seconds=0.05 if listing == "persistent" else 3),
        output=tmp_path / "guard.json",
        lock_path=tmp_path / "lock",
    )
    if listing == "persistent":
        assert receipt.state == "ABORTED"
        assert receipt.reason == "TIME_LIMIT"
        assert len(observations) >= 2
    else:
        assert receipt.state == "PASSED"
        assert receipt.returncode == 0
        assert len(observations) >= 5
    assert len(cleanup) == 1
