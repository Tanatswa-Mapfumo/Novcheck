"""Fixed typed planner failure fixture after real production-worker native ACK."""

import ctypes
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.models import CohortRunV1

OWNER = "tests/integration/test_private_alpha_budget_failure.py"


def verify_budget_authority(evidence: Path, *, config: Path) -> dict[str, Any]:
    path = evidence / "budget-failure-authority.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular typed-budget fixture authority required")
    authority = json.loads(path.read_bytes())
    run = CohortRunV1.model_validate_json((evidence / "run.json").read_bytes())
    if (
        set(authority)
        != {
            "contract_kind",
            "schema_version",
            "run_id",
            "source_sha256",
            "job_id",
            "config",
            "config_sha256",
            "deadline_seconds",
            "max_model_calls",
        }
        or authority["contract_kind"] != "novcheck-budget-failure-after-native-ack-v1"
        or type(authority["schema_version"]) is not int
        or authority["schema_version"] != 1
        or authority["run_id"] != run.run_id
        or authority["source_sha256"] != run.source_sha256
        or not isinstance(authority["job_id"], str)
        or re.fullmatch(r"[a-f0-9]{32}", authority["job_id"]) is None
        or OWNER not in run.owners
        or authority["deadline_seconds"] != 60
        or authority["max_model_calls"] != 1
        or authority["config"] != str(config)
        or not config.resolve().is_relative_to(evidence)
        or config.is_symlink()
        or not config.is_file()
        or hashlib.sha256(config.read_bytes()).hexdigest() != authority["config_sha256"]
        or os.path.lexists(evidence / "neutral-authority.json")
    ):
        raise ValueError("typed-budget boundary requires its distinct run/source/config authority")
    return authority


def install_budget_boundary(run: CohortRunV1) -> None:
    import novelty_harness.web.assessment as assessment

    authority = json.loads((run.evidence_root / "budget-failure-authority.json").read_bytes())
    verify_budget_authority(run.evidence_root, config=Path(authority["config"]))

    async def fail_after_native_ack(
        request: Any, *, settings: Any, data_dir: Path, progress: Any
    ) -> Any:
        from novelty_harness.application.execution_budget import (
            initial_pending_work,
            partition_targets,
            plan_execution_budget,
            require_budget_feasible,
        )
        from novelty_harness.domain.mcu import MCUGraph
        from novelty_harness.web.assessment import WireBudget
        from scripts.recovery.test_cohort._entry_helper import native_bridge
        from tests.fixtures.reference_batch import reference_inputs

        context = native_bridge().context()
        guard = ctypes.CDLL(context["paths"][4])
        guard.novcheck_guard_is_ready.argtypes = []
        guard.novcheck_guard_is_ready.restype = ctypes.c_int
        if (
            context["role"] != 5
            or guard.novcheck_guard_is_ready() != 1
            or settings.deadline_seconds != 60
            or settings.max_model_calls != 1
            or data_dir.name != authority["job_id"]
            or not data_dir.resolve().is_relative_to(run.evidence_root)
            or not (data_dir / "ready.json").is_file()
            or not request.input_text
        ):
            raise AssertionError("typed planner fixture requires actual production native ACK")
        idea, decomposition, _ = reference_inputs()
        graph = MCUGraph(
            idea_id=idea.idea_id,
            mcus=(decomposition.candidates[0].mcu,),
            provenance=idea.provenance,
        )
        partition = partition_targets(tuple(m.mcu_id for m in graph.mcus))
        plan = plan_execution_budget(
            graph=graph,
            snapshot=WireBudget(
                data_dir / "model-attempts.jsonl", limit=settings.max_model_calls, category="model"
            ).snapshot(),
            partition=partition,
            pending=initial_pending_work(graph, partition),
        )
        bootstrap.write_record_new(
            data_dir / "native-budget-plan.json", plan.model_dump(mode="json")
        )
        bootstrap.write_record_new(
            data_dir / "budget-boundary.json",
            {
                "state": "ACTUAL_POST_NATIVE_ACK_TYPED_BUDGET_PLANNER",
                "native_guard_ready": True,
                "native_pid": context["pid"],
                "source_sha256": run.source_sha256,
                "job_id": data_dir.name,
                "plan_sha256": bootstrap.digest_file(data_dir / "native-budget-plan.json"),
                "provider_dispatches": 0,
            },
        )
        require_budget_feasible(plan)
        raise AssertionError("actual typed budget planner did not reject the fixture")

    assessment.run_live_assessment = fail_after_native_ack
