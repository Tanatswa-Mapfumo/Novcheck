"""One audited continuation of a fully accounted failed owned test control.

This is not incident recovery or general admission. The original marker remains
in place until a new actual positive refusal and all actual tool waits complete.
"""

import fcntl
import hashlib
import json
import os
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap, environment
from scripts.recovery.test_cohort.models import RuntimeManifestV1, ToolReceiptV1
from scripts.recovery.test_cohort.wire import decode_frame

REVIEW_SHA256 = "c71a6255064412d3cbb42eca7b95c60a76bad705dfa08bc5bda6dd65531450ae"
MARKER_KIND = "novcheck-owned-admission-refusal-control-v1"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def known_failed_control(root: Path, previous: Path) -> dict[str, Any]:
    previous = previous.resolve()
    marker = root / ".git" / bootstrap.FENCE_NAME
    if not previous.is_relative_to(root / ".novelty-harness/alpha-evidence") or marker.is_symlink():
        raise ValueError("exact local owned test marker required")
    stat = marker.stat()
    raw = marker.read_bytes()
    record = json.loads(raw)
    if (
        record.get("kind") != MARKER_KIND
        or record.get("evidence") != str(previous)
        or raw != (previous / "outer-intent.json").read_bytes()
    ):
        raise ValueError("an incident or changed marker cannot use owned-control continuation")
    review = previous.parent.parent / "independent-owned-marker-review.md"
    if _sha(review) != REVIEW_SHA256:
        raise ValueError("exact independent continuation disposition is required")
    original = json.loads((previous / "receipt.json").read_bytes())
    run = json.loads((previous / "run.json").read_bytes())
    frame = decode_frame((previous / "startup.bin").read_bytes())
    if (
        original["control"] != "ordinary-admission-refusal"
        or original["role"] != 1
        or original["exit_code"] != 1
        or original["raw_wait"] != [original["actual_pid"], 256]
        or not original["native_ready"]
        or not original["ack_sent"]
        or original["failure"] is not None
        or frame.role.value != 1
        or frame.run_nonce != record["run"]
        or run["run_id"] != record["run"]
        or original["natural_eof_ns"] is None
        or (previous / "births").exists()
    ):
        raise ValueError("failed control has unresolved or foreign execution facts")
    host = bootstrap.current_host_identity()
    if any(record[key] != host[key] for key in ("machine_digest", "boot_digest")):
        raise ValueError("owned-control continuation requires the same observed host/boot")
    dispatch_path = previous / "ordinary-refusal/metadata-dispatches.json"
    dispatches = json.loads(dispatch_path.read_bytes())["actual"]
    intents = sorted(previous.glob("ordinary-refusal/metadata-*/intent.json"))
    events = [
        json.loads(line) for line in (previous / "native-events.jsonl").read_text().splitlines()
    ]
    waits = [event for event in events if event["event"] == "ACTUAL_WAIT"]
    if len(dispatches) != 3 or len(intents) != 3 or len(waits) != 3:
        raise ValueError("original tool inventory is incomplete")
    pins: dict[str, str] = {}
    for item, intent in zip(dispatches, intents, strict=True):
        path = intent.with_name("receipt.json")
        tool = ToolReceiptV1.model_validate_json(path.read_bytes())
        if (
            Path(item["tool_receipt"]) != path
            or tool.profile != "git_metadata"
            or tool.argv not in bootstrap.git_metadata_argv(root)
            or tool.state != "SUCCEEDED"
            or tool.exit_code != 0
            or not tool.ready
            or not tool.ack
            or not tool.cleanup_complete
            or tool.raw_wait != (tool.actual_pid, 0)
            or item["raw_wait"] != [tool.actual_pid, 0]
            or len(
                [
                    event
                    for event in waits
                    if event["observed"] == tool.actual_pid and event["status"] == 0
                ]
            )
            != 1
        ):
            raise ValueError("original actual no-fork tool wait is unresolved")
        for file in (intent, path, intent.with_name("tool-capability.json")):
            pins[str(file)] = _sha(file)
    if list(previous.glob("ordinary-refusal/**/tool.execution.blocked")):
        raise ValueError("an unresolved tool fence defeats continuation")
    for name in ("receipt.json", "run.json", "startup.bin", "native-events.jsonl", "stdout.log"):
        pins[str(previous / name)] = _sha(previous / name)
    return {
        "original_run_id": record["run"],
        "original_case": str(previous),
        "marker_sha256": hashlib.sha256(raw).hexdigest(),
        "marker_device": stat.st_dev,
        "marker_inode": stat.st_ino,
        "review_sha256": REVIEW_SHA256,
        "proof_files": pins,
    }


@contextmanager
def continuation_admission(root: Path, previous: Path) -> Generator[int]:
    fd = os.open(
        root / ".git/novcheck-resource.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        known_failed_control(root, previous)
        if (previous.parent / "owned-control-continuation-attempt.json").exists():
            raise ValueError("owned-control continuation is single-use; no automatic retry")
        yield fd
    finally:
        os.close(fd)


def continuation_record(
    root: Path, previous: Path, *, run_id: str, source: str, runtime: str, evidence: Path
) -> dict[str, Any]:
    proof = known_failed_control(root, previous)
    if run_id == proof["original_run_id"]:
        raise ValueError("a continuation must not reuse the old run identity or deadlines")
    record = {
        "contract_kind": "novcheck-owned-control-continuation-v1",
        "schema_version": 1,
        **proof,
        "new_run_id": run_id,
        "new_source_sha256": source,
        "new_runtime_sha256": runtime,
        "new_evidence": str(evidence),
    }
    bootstrap.write_record_new(previous.parent / "owned-control-continuation-attempt.json", record)
    bootstrap.write_record_new(evidence / "resume-of-owned-control.json", record)
    return record


def assert_continuation_binding(root: Path, context: Mapping[str, Any]) -> None:
    path = Path(context["paths"][5]) / "resume-of-owned-control.json"
    record = json.loads(path.read_bytes())
    marker = root / ".git" / bootstrap.FENCE_NAME
    stat = marker.stat()
    original = json.loads(marker.read_bytes())
    if (
        record["contract_kind"] != "novcheck-owned-control-continuation-v1"
        or record["schema_version"] != 1
        or record["review_sha256"] != REVIEW_SHA256
        or record["new_run_id"] != context["digests"][0]
        or record["new_source_sha256"] != context["digests"][2]
        or record["new_runtime_sha256"] != context["digests"][3]
        or record["new_evidence"] != context["paths"][5]
        or original.get("kind") != MARKER_KIND
        or original["run"] != record["original_run_id"]
        or original["evidence"] != record["original_case"]
        or _sha(marker) != record["marker_sha256"]
        or (stat.st_dev, stat.st_ino) != (record["marker_device"], record["marker_inode"])
    ):
        raise ValueError("owned continuation marker/source/capability binding differs")
    for name, expected in record["proof_files"].items():
        if _sha(Path(name)) != expected:
            raise ValueError("owned continuation original accounting changed")


def refresh_control_runtime(root: Path, previous: Path, evidence: Path) -> RuntimeManifestV1:
    """Refresh only copied files/helper; no build, tool, installation or test job."""
    from scripts.recovery.test_cohort.entry_probes import source_inventory

    with continuation_admission(root, previous):
        evidence.mkdir(parents=True, exist_ok=False)
        old_run = json.loads((previous / "run.json").read_bytes())
        old = RuntimeManifestV1.model_validate_json(Path(old_run["runtime_manifest"]).read_bytes())
        build = (
            root
            / ".novelty-harness/alpha-evidence/20261115/workflow-correction-execution"
            / "runner-replacement-execution-20261126/P2/native-green-01/native-build/build.json"
        )
        native = json.loads(build.read_bytes())
        if any(_sha(Path(path)) != expected for path, expected in native["source_digests"].items()):
            raise ValueError("changed native input forbids no-build continuation")
        if _sha(Path(native["executable"])) != native["executable_sha256"]:
            raise ValueError("preserved actual native executable changed")
        source = source_inventory(root)
        original = environment.file_inventory(root / ".venv")
        helper = root / "scripts/recovery/test_cohort/_entry_helper.py"
        runtime = RuntimeManifestV1.model_validate(
            old.model_dump(mode="python")
            | {
                "source_files": source,
                "source_sha256": environment.inventory_digest(source),
                "environment_sha256": environment.inventory_digest(original),
                "executable": Path(native["executable"]),
                "executable_sha256": native["executable_sha256"],
                "helper": helper,
                "helper_sha256": _sha(helper),
                "stdlib_platform": bootstrap.platform_source_path(),
                "stdlib_platform_sha256": _sha(bootstrap.platform_source_path()),
            }
        )
        copied = environment.build_test_environment(root, evidence / "runtime", runtime)
        bootstrap.write_record_new(
            evidence / "preserved-native-build.json",
            {
                "build_receipt": str(build),
                "build_sha256": _sha(build),
                "native_inputs_unchanged": True,
                "new_native_builds": 0,
                "prerequisite_requalification": (
                    "Final P3 source still requires complete fixed controls"
                ),
            },
        )
        return copied.runtime
