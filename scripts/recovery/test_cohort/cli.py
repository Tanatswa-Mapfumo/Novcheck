"""Fixed native controls and closed typed coordinator operations."""

from pathlib import Path

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort._entry_helper import native_bridge
from scripts.recovery.test_cohort.births import admitted_run
from scripts.recovery.test_cohort.models import CohortRunV1, CoordinatorOperationV1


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


def validate_operation(run: CohortRunV1, value: object) -> CoordinatorOperationV1:
    from scripts.recovery.test_cohort.original_templates import OWNERS

    command = CoordinatorOperationV1.model_validate(value)
    if command.owner not in OWNERS or command.owner not in run.owners:
        raise ValueError("operation owner is outside the exact registered scope")
    if (
        not command.output.is_absolute()
        or command.output.is_symlink()
        or not command.output.resolve().is_relative_to(run.evidence_root)
        or command.output.exists()
    ):
        raise ValueError("operation requires fresh owned output")
    for path in (command.inventory, command.receipt):
        if path is not None and (
            not path.is_absolute()
            or path.is_symlink()
            or not path.resolve().is_relative_to(
                run.source_root / ".novelty-harness/alpha-evidence"
            )
        ):
            raise ValueError("operation input escapes local alpha evidence")
    if (
        (
            command.operation == "collect"
            and (command.inventory is not None or command.receipt is not None)
        )
        or (
            command.operation == "run"
            and (command.inventory is None or command.receipt is not None)
        )
        or (
            command.operation == "verify"
            and (command.receipt is None or command.inventory is not None)
        )
    ):
        raise ValueError("operation argument shape is not registered")
    return command


def execute_admitted_operation(marker: Path) -> None:
    """Only the three typed operations; qualification precedes every root birth."""
    import json

    from scripts.recovery.test_cohort import controller
    from scripts.recovery.test_cohort.cohort_execution import cleanup_accounted
    from scripts.recovery.test_cohort.qualification import require_qualified_entry

    context = native_bridge().context()
    run = admitted_run(context)
    if context["role"] != 1 or context["fds"][3] != -1 or marker.parent != run.evidence_root:
        raise ValueError("actual zero-writer coordinator operation required")
    terminal = run.evidence_root / "operation-terminal.json"
    try:
        command = validate_operation(
            run, json.loads((run.evidence_root / "operation.json").read_bytes())
        )
        require_qualified_entry(
            run, run.runtime_manifest.parent.parent / "entry-qualification.json"
        )
        if command.operation == "collect":
            result = controller.collect_owner(run, owner=command.owner, evidence=command.output)
            state, result_path = "COLLECTED", result.path
            facts = json.loads((command.output / "collection/root-observation.json").read_bytes())
            accounted = cleanup_accounted(run, facts)
        elif command.operation == "run":
            if command.inventory is None:
                raise ValueError("exact collection inventory required")
            receipt = controller.execute_owner(
                run, inventory=command.inventory, owner=command.owner, evidence=command.output
            )
            state, result_path = receipt.state, command.output / "receipt.json"
            facts = json.loads((command.output / "root-observation.json").read_bytes())
            accounted = cleanup_accounted(run, facts)
        else:
            if command.receipt is None:
                raise ValueError("exact completed receipt required")
            controller.verify_cohort_receipt(command.receipt, root=run.source_root)
            command.output.mkdir(parents=True, exist_ok=False)
            state, result_path, accounted = "VERIFIED", command.receipt, True
        bootstrap.write_record_new(
            terminal,
            {"state": state, "result": str(result_path), "all_child_cleanup_accounted": accounted},
        )
        marker.write_text(state)
        if state not in {"COLLECTED", "PASSED", "VERIFIED"}:
            raise SystemExit(1)
    except Exception as exc:
        # A pre-birth refusal has no kernel child. Once an INTENT exists, absent
        # terminal accounting keeps the outer fence; no guess repairs it.
        if not terminal.exists():
            bootstrap.write_record_new(
                terminal,
                {
                    "state": "REFUSED_BEFORE_BIRTH"
                    if not (run.evidence_root / "births").exists()
                    else "INCOMPLETE",
                    "error_category": type(exc).__name__,
                    "all_child_cleanup_accounted": not (run.evidence_root / "births").exists(),
                },
            )
        raise
