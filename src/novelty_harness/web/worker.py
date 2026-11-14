"""Durable transport lifecycle around an application-owned assessment callable.

This module does not construct scientific results or confer native authority.
The production callable must complete native validation/export before returning.
"""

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


def _no_launch(directory: Path, descriptor: int) -> int:
    raise RuntimeError("a worker cannot launch another job")


def run_job(
    directory: Path,
    lock_fd: int,
    operation: AssessmentOperation,
    *,
    timeout_seconds: float,
) -> None:
    """Run only in a fresh dedicated supervisor that inherited admission ownership."""
    store = JobStore(directory.parent, launcher=_no_launch, recover=False)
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
