"""Small source-bound coordinator/metadata qualification, never general dispatch."""

from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap, environment
from scripts.recovery.test_cohort.entry_probes import fixed_entry_case, prepare_runtime
from scripts.recovery.test_cohort.models import RuntimeManifestV1


def qualify_native_controller(
    *,
    root: Path,
    evidence: Path,
    reuse_build: Path | None = None,
    runtime: RuntimeManifestV1 | None = None,
) -> dict[str, Any]:
    root, evidence = root.resolve(), evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    with bootstrap.hard_deadline(300):
        if runtime is None:
            runtime = prepare_runtime(root, evidence, reuse_build=reuse_build)
        else:
            from scripts.recovery.test_cohort.entry_probes import source_inventory

            if source_inventory(root) != runtime.source_files:
                raise ValueError("coordinator qualification runtime source differs")
        original = environment.file_inventory(root / ".venv")
        manifest_sha = bootstrap.digest_file(
            runtime.executable.parent.parent / "runtime-manifest.json"
        )
        for control in ("coordinator-canary", "metadata-canary", "ordinary-admission-refusal"):
            result = fixed_entry_case(root, runtime, evidence / control, control)
            assert (
                result["exit_code"] == 0 and result["payload_marker"] and result["failure"] is None
            ), result
            assert (
                result["outer_cleanup_complete"] and not (evidence / control / "births").exists()
            ), result
        environment.verify_file_inventory(root / ".venv", original)
        environment.verify_runtime_inventory(runtime, manifest_sha256=manifest_sha)
    result = {
        "state": "QUALIFIED_FIXED_COORDINATOR_CONTROLS",
        "controls": 3,
        "actual_git_tool_waits": 5,
        "actual_system_tool_waits": 2,
        "runtime": str(runtime.executable),
        "not_general_owner_or_T8_T9_readiness": True,
    }
    bootstrap.write_record_new(evidence / "result.json", result)
    return result
