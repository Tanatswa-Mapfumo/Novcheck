"""Fixed source-pinned qualification controls, never arbitrary Python payloads."""

import hashlib
import os
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.models import ToolRecipeV1


def startup_script(control_id: str, slots: dict[str, str]) -> str:
    if set(slots) != {"marker"}:
        raise ValueError("fixed startup control requires one marker path")
    marker = Path(slots["marker"])
    if not marker.is_absolute() or "\0" in str(marker):
        raise ValueError("absolute control marker required")
    prefix = f"from pathlib import Path; Path({str(marker)!r}).write_text('payload'); "
    if control_id.startswith("host-"):
        from scripts.recovery.test_cohort.host_canaries import host_canary_script

        return host_canary_script(control_id, marker)
    if control_id in {"coordinator-canary", "metadata-canary", "ordinary-admission-refusal"}:
        return (
            "from pathlib import Path; "
            "from scripts.recovery.test_cohort.cli import run_fixed_control; "
            f"run_fixed_control({control_id!r},Path({str(marker)!r}))"
        )
    if control_id == "coordinator-operation":
        return (
            "from pathlib import Path; "
            "from scripts.recovery.test_cohort.cli import execute_admitted_operation; "
            f"execute_admitted_operation(Path({str(marker)!r}))"
        )
    if control_id.startswith("birth-parent-"):
        control = control_id.removeprefix("birth-parent-")
        if control not in {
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
        }:
            raise ValueError("unregistered birth control")
        return (
            "from pathlib import Path; "
            "from scripts.recovery.test_cohort.birth_probes import run_parent; "
            f"run_parent({control!r},Path({str(marker)!r}))"
        )
    if control_id == "payload":
        return prefix + "print('PAYLOAD_EXECUTED')"
    if control_id == "diagnostic":
        return prefix + (
            "import sys,os,json,time,pydantic,novelty_harness; "
            "import _novcheck_cohort_native as n; "
            "print(json.dumps({'executable':sys.executable,'version':sys.version.split()[0],"
            "'prefix':sys.prefix,'isolated':sys.flags.isolated,'ignore_environment':sys.flags.ignore_environment,"
            "'dont_write_bytecode':sys.flags.dont_write_bytecode,'hash':hash('novcheck-seed-diagnostic'),"
            "'seed_env':os.environ.get('PYTHONHASHSEED'),'native_ns':n.now_ns(),"
            "'python_ns':time.monotonic_ns(),'pydantic_origin':pydantic.__file__,"
            "'application_origin':novelty_harness.__file__}))"
        )
    if control_id == "public-close":
        return (
            "import os,time,_novcheck_cohort_native as n; "
            "os.close(n.context()['fds'][3]); " + prefix + "time.sleep(.4)"
        )
    if control_id == "observer":
        return prefix + "import time; time.sleep(.4)"
    if control_id == "held-gil":
        return prefix + "import _novcheck_cohort_native as n; n.hold_gil_fixture()"
    if control_id == "constructor-stall":
        # No payload marker before the deliberately non-returning constructor.
        return (
            "import sys,os,json,subprocess,_novcheck_cohort_native as n; "
            "c=n.context(); f=open(c['paths'][6],'x'); f.write(json.dumps({'state':'INCOMPLETE',"
            "'birth':'PENDING','child_status':None})); f.flush(); os.fsync(f.fileno()); "
            "n.begin_launch(n.now_ns()+1000000000); "
            "subprocess.Popen([sys.executable,'-B','-c','raise SystemExit(99)'],"
            "preexec_fn=n.stall_preexec,pass_fds=(c['fds'][3],c['fds'][6])); "
            + prefix
            + "raise AssertionError('constructor unexpectedly returned')"
        )
    raise ValueError("unregistered fixed startup control")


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
