"""Fixed neutral post-native-ACK application failure; no provider dispatch."""

import ctypes
import hashlib
import json
from pathlib import Path
from typing import Any

from scripts.recovery.test_cohort import bootstrap
from scripts.recovery.test_cohort.models import CohortRunV1


def verify_neutral_authority(evidence: Path, *, config: Path) -> dict[str, Any]:
    authority = json.loads((evidence / "neutral-authority.json").read_bytes())
    run = CohortRunV1.model_validate_json((evidence / "run.json").read_bytes())
    if (
        set(authority)
        != {
            "contract_kind",
            "schema_version",
            "run_id",
            "config",
            "config_sha256",
            "deadline_seconds",
        }
        or authority["contract_kind"] != "novcheck-neutral-after-native-ack-v1"
        or authority["schema_version"] != 1
        or authority["run_id"] != run.run_id
        or authority["deadline_seconds"] != 60
        or authority["config"] != str(config)
        or not config.resolve().is_relative_to(evidence)
        or config.is_symlink()
        or hashlib.sha256(config.read_bytes()).hexdigest() != authority["config_sha256"]
    ):
        raise ValueError("neutral callback requires exact source-bound config authority")
    return authority


def install_neutral_boundary(run: CohortRunV1) -> None:
    import novelty_harness.web.assessment as assessment

    authority = json.loads((run.evidence_root / "neutral-authority.json").read_bytes())
    verify_neutral_authority(run.evidence_root, config=Path(authority["config"]))

    async def fail_after_native_ack(
        request: Any, *, settings: Any, data_dir: Path, progress: Any
    ) -> Any:
        from scripts.recovery.test_cohort._entry_helper import native_bridge

        context = native_bridge().context()
        guard = ctypes.CDLL(context["paths"][4])
        guard.novcheck_guard_is_ready.argtypes = []
        guard.novcheck_guard_is_ready.restype = ctypes.c_int
        if (
            context["role"] != 5
            or guard.novcheck_guard_is_ready() != 1
            or settings.deadline_seconds != 60
        ):
            raise AssertionError("neutral callback was not reached after actual native ACK")
        if not (data_dir / "ready.json").is_file() or not request.input_text:
            raise AssertionError("production request/READY boundary is missing")
        bootstrap.write_record_new(
            data_dir / "neutral-boundary.json",
            {
                "state": "ACTUAL_POST_NATIVE_ACK_APPLICATION_BOUNDARY",
                "deadline_seconds": settings.deadline_seconds,
                "native_guard_ready": True,
                "native_pid": context["pid"],
                "provider_dispatches": 0,
            },
        )
        raise RuntimeError("fixed neutral application failure")

    assessment.run_live_assessment = fail_after_native_ack
