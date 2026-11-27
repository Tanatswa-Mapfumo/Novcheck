"""Fixed native controls and closed typed coordinator operations."""

from pathlib import Path

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run


def run_fixed_control(control: str, marker: Path) -> None:
    context = native_bridge().context()
    run = admitted_run(context)
    if context["role"] != 1 or context["fds"][3] != -1 or marker.parent != run.evidence_root:
        raise ValueError("actual fixed zero-writer coordinator required")
    if control == "coordinator-canary":
        result = {"state": "ACTUAL_ZERO_WRITER_COORDINATOR", "role": 1, "public_writer": None}
    elif control == "metadata-canary":
        from scripts.recovery.test_cohort.git_metadata import original_metadata_bridge

        target = run.evidence_root / "metadata-canary"
        target.mkdir()
        import subprocess

        with original_metadata_bridge(run.source_root, target) as actual:
            names = subprocess.check_output(bootstrap.git_metadata_argv(run.source_root)[0])
            head = subprocess.check_output(
                bootstrap.git_metadata_argv(run.source_root)[1], text=True
            )
        assert b"uv.lock\0" in names and len(head.strip()) == 40
        assert len(actual) == 2 and all(
            item["exit_code"] == 0 and item["cleanup_complete"] for item in actual
        )
        result = {"state": "ACTUAL_FIXED_METADATA_TOOL_CONTROL", "actual_tool_waits": len(actual)}
    elif control == "ordinary-admission-refusal":
        from scripts.recovery.test_cohort.git_metadata import ordinary_admission_refusal

        result = ordinary_admission_refusal(run.source_root, run.evidence_root / "ordinary-refusal")
    else:
        raise ValueError("unregistered fixed coordinator control")
    bootstrap.write_record_new(run.evidence_root / "fixed-control.json", result)
    marker.write_text("fixed coordinator payload completed")
