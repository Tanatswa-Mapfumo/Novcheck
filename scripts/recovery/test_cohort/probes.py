"""Fixed source-pinned qualification controls, never arbitrary Python payloads."""

import hashlib
import os
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.models import ToolRecipeV1


def qualify_native_tools(*, root: Path, evidence: Path) -> dict[str, Any]:
    evidence.mkdir(parents=True, exist_ok=False)
    source = root / "tests/fixtures/test_cohort/tool_probe.c"
    object_path = evidence / "compile-plan/tool_probe.o"
    binary = evidence / "link-plan/tool_probe"
    pins = {str(source): hashlib.sha256(source.read_bytes()).hexdigest()}
    for name in ("__init__.py", "bootstrap.py", "models.py", "probes.py", "wire.py"):
        path = Path(__file__).resolve().parent / name
        pins[str(path)] = bootstrap.digest_file(path)
    identity = os.urandom(32).hex()

    def recipe(
        profile: str,
        argv: list[str],
        outputs: list[str],
        parent: Path | None = None,
        timeout: float = 30,
        cleanup: float = 5,
    ) -> ToolRecipeV1:
        return ToolRecipeV1.model_validate(
            {
                "profile": profile,
                "argv": argv,
                "output_paths": outputs,
                "source_digests": pins,
                "admission_identity": identity,
                "plan_receipt": str(parent) if parent else None,
                "timeout_seconds": timeout,
                "cleanup_seconds": cleanup,
            }
        )

    receipts: list[dict[str, Any]] = []
    with bootstrap.hard_deadline(125):
        for label, args, output in (
            (
                "compile",
                ["-std=c11", "-Wall", "-Wextra", "-Werror", "-c", str(source)],
                object_path,
            ),
            ("link", [str(object_path)], binary),
        ):
            if label == "link":
                pins[str(object_path)] = bootstrap.digest_file(object_path)
            plan = recipe(
                "clang_plan",
                [
                    str(bootstrap.CLANG),
                    "-###",
                    "-isysroot",
                    str(bootstrap.SDK),
                    *args,
                    "-o",
                    str(output),
                ],
                [str(output)],
            )
            planned = bootstrap.run_tool_recipe(
                plan, root=root, evidence=evidence / f"{label}-plan"
            ).model_dump(mode="json")
            assert planned["state"] == "SUCCEEDED", planned
            assert len(planned["planned_jobs"]) == 1, planned
            job = planned["planned_jobs"][0]
            profile = "clang_cc1" if label == "compile" else "ld"
            actual = recipe(profile, job, [str(output)], evidence / f"{label}-plan/receipt.json")
            result = bootstrap.run_tool_recipe(
                actual, root=root, evidence=evidence / label
            ).model_dump(mode="json")
            assert result["state"] == "SUCCEEDED", result
            receipts.extend([planned, result])
        expected = {
            "success": (0, "TOOL_OK"),
            "exit7": (7, "TOOL_EXIT7"),
            "deny_fork": (0, "FORK_DENIED"),
            "deny_spawn": (0, "SPAWN_DENIED"),
        }
        for mode, (code, marker) in expected.items():
            item = recipe(
                "native_tool_probe", [str(binary), mode], [], evidence / "link/receipt.json"
            )
            result = bootstrap.run_tool_recipe(
                item, root=root, evidence=evidence / mode
            ).model_dump(mode="json")
            assert result["exit_code"] == code and result["cleanup_complete"], result
            assert (evidence / mode / "tool.log").read_text().strip() == marker
            receipts.append(result)
        item = recipe(
            "native_tool_probe",
            [str(binary), "resist_term"],
            [],
            evidence / "link/receipt.json",
            timeout=0.5,
            cleanup=1,
        )
        result = bootstrap.run_tool_recipe(
            item, root=root, evidence=evidence / "timeout"
        ).model_dump(mode="json")
        assert result["timed_out"] and result["exit_code"] < 0 and result["cleanup_complete"], (
            result
        )
        assert (evidence / "timeout/tool.log").read_text().strip() == "TOOL_WAIT"
        receipts.append(result)
        item = recipe(
            "native_tool_probe",
            [str(binary), "success"],
            [],
            evidence / "link/receipt.json",
            timeout=0.5,
            cleanup=1,
        )
        result = bootstrap.run_missing_ack_control(
            item, root=root, evidence=evidence / "missing-ack"
        )
        assert result["ready"] and not result["ack"] and result["cleanup_complete"], result
        assert result["exit_code"] < 0 and (evidence / "missing-ack/tool.log").read_bytes() == b""
        receipts.append(result)
    summary = {
        "state": "QUALIFIED_FIXED_NATIVE_TOOL_CONTROLS",
        "actual_tool_receipts": len(receipts),
        "expected_negative_exits_preserved": True,
        "fence_retained_after_actual_cleanup": False,
        "source": pins,
        "not_general_cohort_qualification": True,
    }
    bootstrap.write_record_new(evidence / "result.json", summary)
    return summary
