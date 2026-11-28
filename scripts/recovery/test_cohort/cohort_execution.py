"""One finite, actual pytest root with no replacement reaper or status repair."""

import json
import os
import select
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

from scripts.recovery.test_cohort import bootstrap, environment
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run, launch_controller
from scripts.recovery.test_cohort.entry_probes import source_inventory
from scripts.recovery.test_cohort.models import (
    ArtifactPinV1,
    BirthOutcomeV1,
    CohortRunV1,
    RuntimeManifestV1,
)
from scripts.recovery.test_cohort.original_templates import OWNERS


def artifact(path: Path) -> ArtifactPinV1:
    return ArtifactPinV1(path=path, sha256=bootstrap.digest_file(path))


def run_pytest_root(
    run: CohortRunV1, *, owner: str, evidence: Path, collect_only: bool
) -> dict[str, Any]:
    native = native_bridge()
    context = native.context()
    if (
        context["role"] != 1
        or admitted_run(context) != run
        or owner not in run.owners
        or owner not in OWNERS
    ):
        raise ValueError("actual admitted coordinator and exact named owner required")
    if not evidence.resolve().is_relative_to(run.evidence_root) or evidence.exists():
        raise ValueError("fresh owned phase evidence required")
    runtime = RuntimeManifestV1.model_validate_json(run.runtime_manifest.read_bytes())
    if source_inventory(run.source_root) != runtime.source_files:
        raise ValueError("source changed before root creation")
    environment.verify_runtime_inventory(runtime, manifest_sha256=run.runtime_sha256)
    evidence.mkdir(parents=True, exist_ok=False)
    job = evidence / "job.json"
    events = evidence / "pytest.jsonl"
    bootstrap.write_record_new(
        job, {"nodes": [owner], "collect_only": collect_only, "events_path": str(events)}
    )
    argv = (
        sys.executable,
        "-I",
        "-B",
        "-m",
        "scripts.recovery.test_cohort.pytest_driver",
        str(job),
    )
    lease_r, lease_w = os.pipe()
    life_r, life_w = os.pipe()
    env = dict(os.environ)
    for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "PYTEST_CURRENT_TEST"):
        env.pop(name, None)
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", UV_OFFLINE="1")
    process: subprocess.Popen[bytes] | None = None
    actual_wait: tuple[int, int] | None = None
    natural_eof: int | None = None
    forced: int | None = None
    timed_out = False
    unexpected_survivors: list[str] = []
    with (evidence / "pytest.log").open("xb") as output:
        try:
            process = launch_controller(
                argv,
                lifetime_writer=life_w,
                lease_reader=lease_r,
                options={
                    "cwd": run.source_root,
                    "env": env,
                    "stdin": subprocess.DEVNULL,
                    "stdout": output,
                    "stderr": subprocess.STDOUT,
                    "start_new_session": True,
                },
            )
            life_w = -1  # launch_controller closes its sole coordinator writer.
            os.close(lease_r)
            lease_r = -1
            while native.now_ns() < run.owner_deadline_ns:
                observed = os.waitpid(process.pid, os.WNOHANG)
                if observed[0]:
                    actual_wait = observed
                    break
                select.select(
                    [], [], [], min(0.005, max(0, (run.owner_deadline_ns - native.now_ns()) / 1e9))
                )
            if actual_wait is None:
                timed_out = True
                forced = native.now_ns()
                # Only the actually owned, unreaped direct root may be signalled.
                os.kill(process.pid, signal.SIGTERM)
            elif select.select([life_r], [], [], 0)[0] and os.read(life_r, 1) == b"":
                natural_eof = native.now_ns()
            else:
                unexpected_survivors.append("WRITER_SURVIVES_ACTUAL_ROOT_WAIT")
                forced = native.now_ns()
            if forced is not None:
                os.close(lease_w)
                lease_w = -1
                while native.now_ns() < run.cleanup_deadline_ns - 100_000_000:
                    if actual_wait is None:
                        observed = os.waitpid(process.pid, os.WNOHANG)
                        if observed[0]:
                            actual_wait = observed
                    drained = bool(select.select([life_r], [], [], 0)[0])
                    if actual_wait is not None and drained:
                        if os.read(life_r, 1) != b"":
                            raise ValueError("unexpected lifetime data")
                        break
                    select.select([], [], [], 0.005)
            if actual_wait is not None:
                process.returncode = os.waitstatus_to_exitcode(actual_wait[1])
        finally:
            for fd in (lease_r, lease_w, life_r):
                if fd >= 0:
                    os.close(fd)
            if life_w >= 0:
                # A failure before root admission cannot turn an unresolved birth
                # into a no-child fact; the coordinator's outer fence is retained.
                try:
                    os.close(life_w)
                except OSError:
                    pass
    outcomes: list[BirthOutcomeV1] = []
    pending: list[str] = []
    for intent in sorted((run.evidence_root / "births").glob("*/intent.json")):
        path = intent.with_name("outcome.json")
        if not path.exists():
            pending.append(intent.parent.name)
            continue
        outcome = BirthOutcomeV1.model_validate_json(path.read_bytes())
        outcomes.append(outcome)
        if outcome.status != "ACCEPTED_START":
            pending.append(outcome.birth_id)
    source_after = source_inventory(run.source_root)
    source_same = source_after == runtime.source_files
    environment.verify_runtime_inventory(runtime, manifest_sha256=run.runtime_sha256)
    result = {
        "argv": argv,
        "root_pid": process.pid if process else None,
        "root_wait": actual_wait,
        "timed_out": timed_out,
        "natural_eof_ns": natural_eof,
        "forced_cleanup_ns": forced,
        "observer_zero_writers": life_w == -1,
        "surviving_births": unexpected_survivors,
        "pending_births": pending,
        "uncovered_births": [],
        "source_same": source_same,
        "job": str(job),
        "events": str(events),
        "births": [b.model_dump(mode="json") for b in outcomes],
        "seed": env.get("PYTHONHASHSEED", "UNSET"),
        "native_events": str(run.evidence_root / "native-events.jsonl"),
    }
    bootstrap.write_record_new(evidence / "root-observation.json", result)
    return result


def cleanup_accounted(run: CohortRunV1, observation: dict[str, Any]) -> bool:
    """Physical accounting is separate from whether pytest assertions passed."""
    from scripts.recovery.test_cohort.controller import ORPHAN_NODE
    from scripts.recovery.test_cohort.models import BirthIntentV1

    if (
        observation.get("root_wait") is None
        or observation.get("natural_eof_ns") is None
        or observation.get("forced_cleanup_ns") is not None
        or observation.get("pending_births")
        or observation.get("surviving_births")
        or observation.get("uncovered_births")
        or not observation.get("source_same")
        or not observation.get("observer_zero_writers")
    ):
        return False
    raw = observation["root_wait"]
    if type(raw) not in (tuple, list):
        return False
    parts = cast(list[object] | tuple[object, ...], raw)
    if len(parts) != 2 or parts[0] != observation.get("root_pid") or not observation.get("births"):
        return False
    events = [
        json.loads(line)
        for line in (run.evidence_root / "native-events.jsonl").read_text().splitlines()
    ]
    for value in observation["births"]:
        birth = BirthOutcomeV1.model_validate(value)
        if birth.status != "ACCEPTED_START" or birth.actual_pid is None:
            return False
        waits = [
            event
            for event in events
            if event.get("event") == "ACTUAL_WAIT" and event.get("observed") == birth.actual_pid
        ]
        if len(waits) == 1:
            continue
        intent_path = run.evidence_root / "births" / birth.birth_id / "intent.json"
        intent = BirthIntentV1.model_validate_json(intent_path.read_bytes())
        if waits or intent.pytest_node != ORPHAN_NODE or intent.role.value != 5:
            return False
        directory = Path(intent.registered_command.argv[-1]).parent
        parents = [
            event
            for event in events
            if event.get("event") == "ACTUAL_WAIT" and event.get("observed") == intent.parent_pid
        ]
        if (
            len(parents) != 1
            or os.waitstatus_to_exitcode(parents[0]["status"]) != -signal.SIGKILL
            or (directory / "supervision.json").exists()
            or not (directory.parent / "execution.blocked").is_file()
        ):
            return False
    return True
