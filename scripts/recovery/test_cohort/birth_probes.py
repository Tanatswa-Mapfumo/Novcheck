"""Closed P2 native controls; no arbitrary owner or program selection."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from scripts.recovery.test_cohort import bootstrap, environment
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import command_argv, register_command
from scripts.recovery.test_cohort.entry_probes import (
    fixed_entry_case,
    prepare_runtime,
    qualify_native_entry,
)


def run_parent(control: str, marker: Path) -> None:
    native = native_bridge()
    if control == "readonly-runtime":
        target = Path(sys.prefix) / "_novcheck_runtime_write_control.txt"
        try:
            target.write_bytes(b"unexpected mutation")
        except PermissionError:
            marker.write_text("actual write denied")
            return
        raise AssertionError("copied runtime accepted a write")
    mode = {
        "fault-prefix": "fast",
        "unregistered": "fast",
        "constructor-stall": "preexec-stall",
        "missing-startup": "reject-startup",
    }.get(control, control)
    child_marker = marker.parent / "child.marker"
    slots: dict[str, JsonValue] = {"marker": str(child_marker), "mode": mode, "delay_ms": 0}
    argv = command_argv("canary-child-v1", slots)
    register_command("canary-child-v1", slots, argv)
    if control == "unregistered":
        try:
            subprocess.Popen((*argv[:-1], argv[-1] + ";print('INJECTED')"))
        except ValueError:
            marker.write_text("rejected before constructor")
            return
        raise AssertionError("unregistered argv reached Popen")
    saved_read, saved_write, saved_clock = os.read, os.write, time.monotonic
    faults = {"read": 0, "write": 0, "clock": 0}
    if control == "fault-prefix":

        def corrupt_read(fd: int, size: int) -> bytes:
            if fd == -1:
                faults["read"] += 1
                return b"corrupted-production-read"
            return saved_read(fd, size)

        def corrupt_write(fd: int, data: bytes) -> int:
            if fd == -1 or data == b"G":
                faults["write"] += 1
                raise OSError("fixed production write fault")
            return saved_write(fd, data)

        def corrupt_clock() -> float:
            faults["clock"] += 1
            return -123456789.0

        os.read, os.write, time.monotonic = corrupt_read, corrupt_write, corrupt_clock
    started = native.now_ns()
    kwargs: dict[str, Any] = {"start_new_session": True}
    extra_r = extra_w = -1
    if control == "normal":
        extra_r, extra_w = os.pipe()
        kwargs["pass_fds"] = (extra_w,)
        kwargs["env"] = dict(os.environ, NOVCHECK_CANARY_EXTRA_FD=str(extra_w))
    if control == "constructor-stall":
        kwargs["preexec_fn"] = native.stall_preexec
    child = subprocess.Popen(argv, **kwargs)
    authorized_ns = native.now_ns()
    if extra_w >= 0:
        os.close(extra_w)
    if control == "missing-startup":
        # The returned object/status remains actual; unknown startup is fenced.
        status = child.wait()
        assert status in (70, 71) and not child_marker.exists()
        marker.write_text("unknown startup retained")
        return
    if control == "fault-prefix":
        # Prove the original faults remain installed after the private exchange.
        assert os.read(-1, 1) == b"corrupted-production-read"
        try:
            os.write(-1, b"G")
        except OSError:
            pass
        else:
            raise AssertionError("production write fault was bypassed")
        assert time.monotonic() == -123456789.0
        assert native.now_ns() >= authorized_ns > started
        os.read, os.write, time.monotonic = saved_read, saved_write, saved_clock
    # A real consuming wait; the wrapper must append its exact tuple once.
    observed = os.waitpid(child.pid, 0)
    assert observed == (child.pid, 0), observed
    child.returncode = os.waitstatus_to_exitcode(observed[1])
    assert child.returncode == 0 and child_marker.exists()
    if extra_r >= 0:
        assert os.read(extra_r, 100) == b"ORIGINAL_PASS_FDS"
        os.close(extra_r)
    record = json.loads(child_marker.read_bytes())
    if control != "fork-exec":
        assert record["pid"] == child.pid and record["sid"] == child.pid
    marker.write_text(
        json.dumps(
            {
                "child_pid": child.pid,
                "actual_wait": observed,
                "startup_ns": authorized_ns - started,
                "faults": faults,
            }
        )
    )


def qualify_native_births(
    *, root: Path, evidence: Path, reuse_build: Path | None = None
) -> dict[str, Any]:
    root, evidence = root.resolve(), evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    with bootstrap.hard_deadline(300):
        runtime = prepare_runtime(root, evidence, reuse_build=reuse_build)
        manifest_sha256 = bootstrap.digest_file(
            runtime.executable.parent.parent / "runtime-manifest.json"
        )
        original = environment.file_inventory(root / ".venv")
        outcomes: list[dict[str, Any]] = []
        for control in (
            "normal",
            "fast",
            "close-public",
            "dup-public",
            "fault-prefix",
            "unregistered",
            "constructor-stall",
            "missing-startup",
            "fork-exec",
            "readonly-runtime",
        ):
            result = fixed_entry_case(root, runtime, evidence / control, "birth-parent-" + control)
            assert result["outer_cleanup_complete"] and result["failure"] is None, result
            directory = evidence / control
            if control == "constructor-stall":
                assert result["exit_code"] == 71 and not result["payload_marker"], result
                intents = list((directory / "births").glob("*/intent.json"))
                assert len(intents) == 1
                assert not intents[0].with_name("born.json").exists()
                assert not intents[0].with_name("outcome.json").exists()
                events = [
                    json.loads(line)
                    for line in (directory / "native-events.jsonl").read_text().splitlines()
                ]
                fixture = [e for e in events if e["event"] == "FIXED_PREEXEC_STALL"]
                assert fixture and result["wait_ns"] < fixture[0]["first"], result
                assert result["subject_fence_retained"], result
            else:
                assert result["exit_code"] == 0 and result["payload_marker"], result
            if control not in ("unregistered", "readonly-runtime", "constructor-stall"):
                birth_paths = list((directory / "births").glob("*/outcome.json"))
                assert len(birth_paths) == 1
                birth = json.loads(birth_paths[0].read_bytes())
                events = [
                    json.loads(line)
                    for line in (directory / "native-events.jsonl").read_text().splitlines()
                ]
                waits = [
                    e
                    for e in events
                    if e["event"] == "ACTUAL_WAIT" and e["observed"] == birth["actual_pid"]
                ]
                assert len(waits) == 1, waits
                if control == "missing-startup":
                    assert birth["status"] == "UNKNOWN" and not birth["payload_authorized"]
                else:
                    assert birth["status"] == "ACCEPTED_START" and waits[0]["status"] == 0
                    payload = json.loads((directory / "payload.marker").read_bytes())
                    assert payload["actual_wait"] == [birth["actual_pid"], waits[0]["status"]]
                    if control == "fault-prefix":
                        assert payload["faults"] == {"read": 1, "write": 1, "clock": 1}
            if control == "unregistered":
                assert not (directory / "births").exists()
            if control == "fork-exec":
                assert result["natural_eof_ns"] - result["wait_ns"] >= 300_000_000, result
            outcomes.append(result)
        environment.verify_file_inventory(root / ".venv", original)
        environment.verify_runtime_inventory(runtime, manifest_sha256=manifest_sha256)
        # Native input changed: repeat every mandatory P1 startup assertion using
        # this same final-source runtime, without rebuilding unchanged C inputs.
        startup = qualify_native_entry(root=root, evidence=evidence / "startup", runtime=runtime)
        environment.verify_runtime_inventory(runtime, manifest_sha256=manifest_sha256)
    summary = {
        "state": "QUALIFIED_FIXED_NATIVE_BIRTH_CONTROLS",
        "controls": len(outcomes),
        "mandatory_startup_controls": startup["controls"],
        "runtime": str(runtime.executable),
        "not_general_cohort_or_T8_T9_qualification": True,
    }
    bootstrap.write_record_new(evidence / "result.json", summary)
    return summary
