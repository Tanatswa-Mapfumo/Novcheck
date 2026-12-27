"""Durable transport lifecycle around an application-owned assessment callable.

This module does not construct scientific results or confer native authority.
The production callable must complete native validation/export before returning.
"""

import asyncio
import ctypes
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, JsonValue

from novelty_harness.web.jobs import AlphaSubmission, JobStore
from novelty_harness.web.supervision import run_owned_operation


class WorkerReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    assessment_id: str
    report_id: str
    outputs: dict[str, str]


AssessmentOperation = Callable[[AlphaSubmission, Path, Callable[[str], None]], WorkerReport]


def reject_nested_launch(directory: Path, descriptor: int) -> int:
    raise RuntimeError("a worker cannot launch another job")


def run_job(
    directory: Path,
    lock_fd: int,
    operation: AssessmentOperation,
    *,
    timeout_seconds: float,
) -> None:
    """Run only in a fresh dedicated supervisor that inherited admission ownership."""
    store = JobStore(directory.parent, launcher=reject_nested_launch, recover=False)
    job_id = directory.name

    def execute() -> dict[str, JsonValue]:
        request = AlphaSubmission.model_validate_json((directory / "request.json").read_text())
        store.progress(job_id, "Starting assessment")
        result = operation(request, directory, lambda stage: store.progress(job_id, stage))
        # Round-trip the interprocess transport; never adopt a caller's mutable model.
        return WorkerReport.model_validate_json(result.model_dump_json()).model_dump(mode="json")

    outcome = run_owned_operation(
        execute, directory=directory, lock_fd=lock_fd, timeout_seconds=timeout_seconds
    )
    if outcome.error_code is not None or outcome.result is None:
        store.fail(
            job_id,
            outcome.error_code or "WORKER_RESULT_INVALID",
            interrupted=outcome.timed_out or not outcome.cleanup_complete,
        )
        return
    try:
        result = WorkerReport.model_validate(outcome.result)
        store.complete(
            job_id,
            {kind: Path(path) for kind, path in result.outputs.items()},
            assessment_id=result.assessment_id,
            report_id=result.report_id,
        )
    except (ValueError, OSError):
        store.fail(job_id, "WORKER_RESULT_INVALID")


def main() -> int:
    """Fixed native-guarded production entry. No callable/module dispatch input."""
    from novelty_harness.application.execution_budget import (
        AssessmentBudgetInfeasible,
        AssessmentStoppedAfterDecomposition,
    )
    from novelty_harness.domain.assessment import AssessmentRequest
    from novelty_harness.domain.ids import new_idea_id
    from novelty_harness.web.assessment import run_live_assessment
    from novelty_harness.web.config import read_private_settings
    from novelty_harness.web.job_failures import TypedWorkerFailureV1
    from novelty_harness.web.jobs import atomic_json
    from novelty_harness.web.macos_guard import verify_native_guard

    if sys.platform != "darwin" or len(sys.argv) != 4:
        return 70
    directory, config, library = (Path(value).absolute() for value in sys.argv[1:])
    try:
        verify_native_guard(library)
        guard = ctypes.CDLL(str(library))
        guard.novcheck_guard_is_ready.argtypes = []
        guard.novcheck_guard_is_ready.restype = ctypes.c_int
        if guard.novcheck_guard_is_ready() != 1:
            return 70
        settings = read_private_settings(config)
        submission = AlphaSubmission.model_validate_json((directory / "request.json").read_bytes())
        store = JobStore(directory.parent, launcher=reject_nested_launch, recover=False)
        store.progress(directory.name, "Starting native assessment")
        request = AssessmentRequest(
            idea_id=new_idea_id(), input_text=submission.idea, as_of=submission.as_of
        )
        result = asyncio.run(
            run_live_assessment(
                request,
                settings=settings,
                data_dir=directory,
                progress=lambda stage: store.progress(directory.name, stage),
            )
        )
        transport = WorkerReport(
            assessment_id=result.assessment_id,
            report_id=result.report_id,
            outputs={kind: str(path) for kind, path in result.outputs.items()},
        )
        atomic_json(directory / "worker-result.json", transport.model_dump(mode="json"))
        return 0
    except AssessmentBudgetInfeasible:
        failure = TypedWorkerFailureV1(
            contract_kind="private-alpha-typed-worker-failure-v1",
            schema_version=1,
            job_id=directory.name,
            error_code="ASSESSMENT_BUDGET_INFEASIBLE",
        )
        atomic_json(directory / "worker-failure.json", failure.model_dump(mode="json"))
        return 1
    except AssessmentStoppedAfterDecomposition:
        # ADR-113: the owner's probe ended the run after decomposition, as asked.
        failure = TypedWorkerFailureV1(
            contract_kind="private-alpha-typed-worker-failure-v1",
            schema_version=1,
            job_id=directory.name,
            error_code="ASSESSMENT_STOPPED_AFTER_DECOMPOSITION",
        )
        atomic_json(directory / "worker-failure.json", failure.model_dump(mode="json"))
        return 1
    except Exception:
        # Full provider/validation exception prose can contain user or secret data.
        # Native artifacts and structured audits retain the actual failure state.
        atomic_json(
            directory / "worker-failure.json", {"error_code": "ASSESSMENT_OPERATION_FAILED"}
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
