"""Exact original Git metadata under the no-fork tool contract, outside the witness."""

import json
import os
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.models import ToolRecipeV1


@contextmanager
def original_metadata_bridge(root: Path, evidence: Path) -> Generator[list[dict[str, Any]]]:
    native = native_bridge()
    context = native.context()
    if context["role"] != 1 or Path(context["paths"][1]) != root:
        raise ValueError("actual source-bound coordinator required")
    allowed = bootstrap.git_metadata_argv(root)
    system = bootstrap.system_metadata_argv(Path(sys.executable))
    sources = {
        str(root / name): bootstrap.digest_file(root / name)
        for name in (
            "scripts/recovery/local_batches.py",
            "scripts/recovery/macos_batches.py",
            "scripts/recovery/test_cohort/bootstrap.py",
            "scripts/recovery/test_cohort/git_metadata.py",
        )
    }
    sources[str(Path(sys.executable))] = bootstrap.digest_file(Path(sys.executable))
    actual: list[dict[str, Any]] = []
    previous = subprocess.check_output

    def exact_check_output(argv: Any, **kwargs: Any) -> Any:
        command = tuple(argv)
        if command in allowed:
            if set(kwargs) - {"text"} or ("text" in kwargs and kwargs["text"] is not True):
                raise ValueError("unreviewed Git metadata options")
            profile = "git_metadata"
            suppressed = False
        elif command == system[0]:
            if kwargs != {"stderr": subprocess.DEVNULL, "text": True, "encoding": "utf8"}:
                raise ValueError("unreviewed uname metadata options")
            profile = "system_metadata"
            suppressed = True
        elif command == system[1]:
            if kwargs != {"stderr": subprocess.DEVNULL, "env": dict(os.environ, LC_ALL="C")}:
                raise ValueError("unreviewed file metadata options/environment")
            profile = "system_metadata"
            suppressed = True
        else:
            raise ValueError("unreviewed Git/system metadata argv/options")
        directory = evidence / f"metadata-{len(actual):02d}"
        remaining = (context["outer_deadline_ns"] - native.now_ns()) / 1e9
        if remaining <= 6:
            raise ValueError("insufficient bounded metadata cleanup allowance")
        recipe = ToolRecipeV1(
            profile=profile,
            argv=command,
            source_digests=sources,
            output_paths=(),
            timeout_seconds=min(30, remaining - 5),
            cleanup_seconds=5,
            admission_identity=context["digests"][0],
            plan_receipt=None,
        )
        receipt = bootstrap.run_tool_recipe(recipe, root=root, evidence=directory)
        output = (directory / "tool.log").read_bytes()
        errors = (directory / "tool.stderr").read_bytes()
        if errors and not suppressed:
            os.write(2, errors)
        record = {
            "argv": list(command),
            "text": kwargs.get("text", False),
            "profile": profile,
            "stderr_suppressed": suppressed,
            "tool_receipt": str(directory / "receipt.json"),
            "exit_code": receipt.exit_code,
            "cleanup_complete": receipt.cleanup_complete,
            "actual_pid": receipt.actual_pid,
            "raw_wait": receipt.raw_wait,
            "policy_ready": receipt.ready,
            "policy_ack": receipt.ack,
        }
        actual.append(record)
        if not receipt.cleanup_complete or receipt.exit_code is None:
            raise ValueError("metadata tool completion is unresolved")
        result = (
            output.decode(kwargs.get("encoding", "utf8")).replace("\r\n", "\n").replace("\r", "\n")
            if kwargs.get("text")
            else output
        )
        if receipt.exit_code:
            raise subprocess.CalledProcessError(receipt.exit_code, list(command), output=result)
        if receipt.state != "SUCCEEDED" or not receipt.ready or not receipt.ack:
            raise ValueError("metadata did not pass its actual tool contract")
        return result

    setattr(subprocess, "check_output", exact_check_output)
    try:
        yield actual
    finally:
        setattr(subprocess, "check_output", previous)
        bootstrap.write_record_new(evidence / "metadata-dispatches.json", {"actual": actual})


def ordinary_admission_refusal(root: Path, evidence: Path) -> dict[str, Any]:
    """Reach the actual original O_EXCL failure after real original source_identity."""
    import importlib

    native = native_bridge()
    context = native.context()
    marker = root / ".git" / bootstrap.FENCE_NAME
    before, marker_bytes = marker.stat(), marker.read_bytes()
    record = json.loads(marker_bytes)
    if (
        record.get("kind") != "novcheck-owned-admission-refusal-control-v1"
        or record.get("run") != context["digests"][0]
    ):
        from scripts.recovery.test_cohort.owned_control import assert_continuation_binding

        assert_continuation_binding(root, context)
    evidence.mkdir(parents=True, exist_ok=False)
    module = importlib.import_module("scripts.recovery.macos_batches")
    reached = False
    with original_metadata_bridge(root, evidence) as dispatches:
        try:
            module.execute(
                cwd=root,
                directory=evidence / "ordinary-attempt",
                native_library=Path(context["paths"][4]),
                nodes=["tests/unit/recovery/test_cohort_models.py"],
                collect_only=False,
                timeout_seconds=30,
                lock_fd=context["fds"][1],
            )
        except FileExistsError as exc:
            if exc.filename != str(marker):
                raise
            reached = True
    current = marker.stat()
    if (
        not reached
        or marker.read_bytes() != marker_bytes
        or (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino)
        or len(dispatches) != 5
        or any(not item["cleanup_complete"] or item["exit_code"] != 0 for item in dispatches)
        or list((evidence / "ordinary-attempt").glob("pytest*"))
        or (Path(context["paths"][5]) / "births").exists()
    ):
        raise ValueError("ordinary fence refusal lacked exact positive evidence")
    result = {
        "state": "ACTUAL_ORDINARY_FENCE_REFUSAL",
        "original_marker_unchanged": True,
        "metadata_tool_waits": len(dispatches),
        "git_tool_waits": 3,
        "system_tool_waits": 2,
        "pytest_births": 0,
        "original_source_identity_executed": True,
    }
    bootstrap.write_record_new(evidence / "receipt.json", result)
    return result
