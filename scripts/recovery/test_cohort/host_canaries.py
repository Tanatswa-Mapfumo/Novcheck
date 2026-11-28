"""Three fixed native host preflights, with original source assertions intact."""

import importlib
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run

CONTROLS = ("host-guard-socket", "host-negative-preflight", "host-neutral-launch")


def host_canary_script(control: str, marker: Path) -> str:
    if control not in CONTROLS or not marker.is_absolute():
        raise ValueError("unregistered fixed host canary")
    return (
        "from pathlib import Path; "
        "from scripts.recovery.test_cohort.host_canaries import run_canary; "
        f"run_canary({control!r},Path({str(marker)!r}))"
    )


def run_canary(control: str, marker: Path) -> None:
    if control not in CONTROLS:
        raise ValueError("unregistered fixed host canary")
    native = native_bridge()
    context = native.context()
    run = admitted_run(context)
    guard = Path(context["paths"][4])
    if context["role"] != 4 or marker.parent != run.evidence_root:
        raise ValueError("actual admitted host probe role required")
    result: dict[str, Any]
    if control == "host-guard-socket":
        import ctypes
        import socket

        from pytest_socket import SocketBlockedError, disable_socket

        library = ctypes.CDLL(str(guard))
        library.novcheck_guard_install.argtypes = [ctypes.c_int]
        library.novcheck_guard_install.restype = ctypes.c_int
        assert library.novcheck_guard_install(context["fds"][2]) == 0
        assert library.novcheck_guard_is_ready() == 1
        denied = 0
        for action in (os.fork, lambda: os.posix_spawn("/bin/true", ["/bin/true"], {})):
            try:
                action()
            except PermissionError:
                denied += 1
            else:
                raise AssertionError("actual kernel descendant policy allowed creation")
        disable_socket(allow_unix_socket=True)
        try:
            socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except SocketBlockedError:
            blocked = True
        else:
            raise AssertionError("offline socket policy was bypassed")
        result = {
            "native_guard_ready": True,
            "actual_kernel_denials": denied,
            "offline_socket_denied": blocked,
        }
    elif control == "host-negative-preflight":
        from scripts.recovery.test_cohort.controller import ORPHAN_NODE, REAPER_NODE

        original = importlib.import_module("tests.unit.web.test_macos_supervision")

        negative = run.evidence_root / "competing-reaper"
        negative.mkdir()
        os.environ["PYTEST_CURRENT_TEST"] = REAPER_NODE + " (call)"
        reaper = cast(
            Callable[[Path, Path], None],
            getattr(original, "test_lost_reaping_ownership_preserves_fence_and_never_signals_pid"),
        )
        reaper(negative, guard)
        inner = json.loads((negative / "job/supervision.json").read_bytes())
        assert inner["exit_code"] is None and inner["cleanup_complete"] is False
        orphan = run.evidence_root / "intentional-orphan"
        orphan.mkdir()
        os.environ["PYTEST_CURRENT_TEST"] = ORPHAN_NODE + " (call)"
        orphan_test = cast(
            Callable[[Path, Path], None],
            getattr(
                original, "test_hard_supervisor_death_releases_actual_worker_lock_despite_held_gil"
            ),
        )
        orphan_test(orphan, guard)
        assert not (orphan / "job/supervision.json").exists()
        assert (orphan / "execution.blocked").is_file()
        result = {
            "original_competing_reaper_assertions": True,
            "competing_inner_exit": None,
            "competing_inner_cleanup": False,
            "original_orphan_assertions": True,
            "orphan_terminal_receipt": "ABSENT",
            "orphan_individual_status": None,
            "orphan_reaper": None,
            "outer_lease_kept_open": True,
        }
    else:
        from novelty_harness.web.jobs import AlphaSubmission, JobStore
        from novelty_harness.web.launch import create_launcher

        config = run.evidence_root / "neutral.env"
        config.write_text(
            'DEEPSEEK_API_KEY="non-secret-never-dispatched"\n'
            'NOVCHECK_ALPHA_PASSWORD="local-neutral-fixture-only"\n'
            "NOVCHECK_ALPHA_DEADLINE_SECONDS=60\n"
        )
        config.chmod(0o600)
        bootstrap.write_record_new(
            run.evidence_root / "neutral-authority.json",
            {
                "contract_kind": "novcheck-neutral-after-native-ack-v1",
                "schema_version": 1,
                "run_id": run.run_id,
                "config": str(config),
                "config_sha256": bootstrap.digest_file(config),
                "deadline_seconds": 60,
            },
        )
        root = run.evidence_root / "neutral-jobs"
        store = JobStore(
            root, launcher=create_launcher(config=config, library=guard, cwd=run.source_root)
        )
        job = store.submit(
            AlphaSubmission(idea="Non-confidential neutral application boundary", consent=True)
        )
        job_id = str(job["job_id"])
        while native.now_ns() < run.owner_deadline_ns:
            status = store.get(job_id)
            if status["state"] in {"failed", "interrupted", "succeeded"}:
                break
            time.sleep(0.01)
        else:
            raise TimeoutError("neutral launch did not reach a terminal state")
        directory = store.directory(job_id)
        inner = json.loads((directory / "supervision.json").read_bytes())
        boundary = json.loads((directory / "neutral-boundary.json").read_bytes())
        assert status["state"] == "failed" and status["formats"] == []
        assert status["error_code"] == "ASSESSMENT_OPERATION_FAILED"
        assert (
            inner["exit_code"] == 1 and inner["cleanup_complete"] is True and not inner["timed_out"]
        )
        assert inner["timeout_seconds"] == 60 and boundary["deadline_seconds"] == 60
        assert not (directory / "model-attempts.jsonl").exists()
        assert not (directory / "worker-result.json").exists()
        # create_launcher owns a real background wait; wait for its observation,
        # never add a consuming call or invent the supervisor's return status.
        while native.now_ns() < run.owner_deadline_ns:
            events = [
                json.loads(line)
                for line in (run.evidence_root / "native-events.jsonl").read_text().splitlines()
            ]
            launch_pids = [
                json.loads((p.parent / "born.json").read_bytes())["pid"]
                for p in (run.evidence_root / "births").glob("*/intent.json")
                if json.loads(p.read_bytes())["registered_command"]["slots"].get("command_kind")
                == "launch-supervisor"
            ]
            if len(launch_pids) == 1 and any(
                e.get("event") == "ACTUAL_WAIT" and e.get("observed") == launch_pids[0]
                for e in events
            ):
                break
            time.sleep(0.005)
        else:
            raise TimeoutError("original launcher wait was not observed")
        result = {
            "actual_jobstore_state": status["state"],
            "actual_error_code": status["error_code"],
            "formats": status["formats"],
            "inner_timeout_seconds": inner["timeout_seconds"],
            "inner_cleanup_complete": inner["cleanup_complete"],
            "actual_boundary": boundary,
            "provider_dispatches": 0,
            "supervisor_status_observed_by_original_wait": True,
        }
    bootstrap.write_record_new(run.evidence_root / "host-canary-result.json", result)
    marker.write_text("fixed host control completed")
